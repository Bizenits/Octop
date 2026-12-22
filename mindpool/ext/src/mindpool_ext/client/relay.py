"""Loopback relay between local experts and the company gateway.

The local ``mindpool-gateway`` provider points here with a per-install relay
key. For each call the relay looks up the conversation id harness put in
``X-Mindpool-Session``, registers that conversation with the server on first
use (getting a call ticket), and forwards with the device token and ticket.
When the server cannot be reached the call is refused with a plain message,
so a new AI turn never runs half-offline.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .dlp_notices import DLP_HEADER
from .runtime import SESSION_HEADER, TICKET_HEADER, ClientRuntime, SessionRefused

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/mindpool/client/relay/v1", tags=["mindpool"])

_LOOPBACK = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"})
OFFLINE_MESSAGE = "离线：连不上公司服务器，这一轮没有发出。连上后重新发送即可。"


# Experts retry 409, 423, 428 and 429 for a minute and then report a rate
# limit; 401 and 403 are shown as a bad API key. A refusal that only a person
# can lift answers 400: no retry, and the message is shown as written.
REFUSED = 400


def _rt(request: Request) -> ClientRuntime:
    rt: ClientRuntime = request.app.state.mindpool_client
    return rt


def _error(status: int, message: str, code: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message, "type": "mindpool_relay", "code": code}},
    )


def _check(request: Request, rt: ClientRuntime) -> JSONResponse | None:
    host = request.client.host if request.client else ""
    if host not in _LOOPBACK:
        return _error(403, "relay only answers this computer", "not_loopback")
    raw = request.headers.get("authorization") or ""
    scheme, _, key = raw.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(key.strip(), rt.state.relay_secret):
        return _error(401, "bad relay key", "unauthorized")
    if rt.state.locked:
        return _error(REFUSED, rt.state.last_error or "与公司的连接已停用", "locked")
    if not rt.state.device_token:
        return _error(REFUSED, "这台电脑还没有完成入网", "not_enrolled")
    return None


def _conversation(header: str) -> str:
    """The thread a call belongs to; empty for titles and memory notes.

    Outside a conversation the harness sends a random id with every call.
    """
    value = header.strip()
    return "" if re.fullmatch(r"[0-9a-f]{32}", value) else value


@router.get("/models", summary="Models offered by the company gateway (local relay)")
async def relay_models(request: Request) -> Response:
    rt = _rt(request)
    if (err := _check(request, rt)) is not None:
        return err
    models = (rt.state.bundle.get("gateway") or {}).get("models") or []
    data = [{"id": m.get("id"), "object": "model", "owned_by": "mindpool"} for m in models]
    return JSONResponse({"object": "list", "data": data})


@router.post("/chat/completions", summary="Chat completion via the company gateway (local relay)")
async def relay_chat(request: Request) -> Response:
    rt = _rt(request)
    if (err := _check(request, rt)) is not None:
        return err
    if rt.state.notice_pending:
        return _error(REFUSED, f"请先在“{_page()}”页阅读并确认说明", "notice_pending")
    body = await request.body()
    conversation = _conversation(request.headers.get(SESSION_HEADER, ""))
    try:
        stream = bool(json.loads(body or b"{}").get("stream"))
    except ValueError:
        return _error(400, "request body is not JSON", "bad_request")

    client = rt.http()
    url = f"{rt.gateway_url()}/chat/completions"
    for attempt in range(2):
        try:
            ticket = await rt.ticket_for(conversation, renew=attempt > 0)
        except SessionRefused as exc:
            return _error(403, str(exc), "session_refused")
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            rt.mark_offline(str(exc))
            return _error(503, OFFLINE_MESSAGE, "offline")
        headers = {
            **rt.device_headers(),
            TICKET_HEADER: ticket,
            "Content-Type": "application/json",
        }
        req = client.build_request("POST", url, content=body, headers=headers)
        try:
            upstream = await client.send(req, stream=True)
        except httpx.HTTPError as exc:
            rt.mark_offline(str(exc))
            return _error(503, OFFLINE_MESSAGE, "offline")
        rt.dlp_notices.add(upstream.headers.get(DLP_HEADER, ""))
        if upstream.status_code == 403 and attempt == 0:
            raw = await upstream.aread()
            await upstream.aclose()
            if b"session_not_registered" in raw:
                continue  # ticket expired or server lost it: register again once
            return Response(raw, status_code=403, media_type="application/json")
        if upstream.status_code >= 400 or not stream:
            raw = await upstream.aread()
            await upstream.aclose()
            if upstream.status_code in (401, 403):
                rt.kick()  # the next sync decides whether the device is locked
            return Response(
                raw,
                status_code=upstream.status_code,
                media_type=upstream.headers.get("content-type", "application/json"),
            )
        return StreamingResponse(
            _pipe(upstream), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )
    return _error(403, "work session is not registered", "session_not_registered")


async def _pipe(upstream: httpx.Response) -> AsyncIterator[bytes]:
    try:
        async for chunk in upstream.aiter_raw():
            yield chunk
    finally:
        await upstream.aclose()


def relay_public_prefix() -> str:
    return "/api/mindpool/client/relay/"


__all__: list[Any] = ["router", "relay_public_prefix"]


def _page() -> str:
    from ..settings import load_settings

    return "公司连接" if load_settings().role == "personal" else "工作模式"
