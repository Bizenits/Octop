"""OpenAI-compatible model gateway for enrolled work devices.

Devices authenticate with their device token as the API key. Provider keys
stay on the server; every call is metered per user and device, and the policy's
daily token quota is enforced before the call is forwarded.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .auth import DeviceAuthError, authenticate_device
from .channels import RETRYABLE, cause, channels
from .dlp import notice_header, refusal
from .policy import AUTO_MODEL, pick_auto, resolve_routes
from .runtime import ServerRuntime
from .store import Device
from .upstream import chat_endpoint

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/mindpool/gw/v1", tags=["mindpool"])

TICKET_HEADER = "X-Mindpool-Ticket"
DLP_HEADER = "X-Mindpool-Dlp"


def _error(status: int, message: str, code: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message, "type": "mindpool_gateway", "code": code}},
    )


def _usage_of(payload: dict[str, Any]) -> tuple[int, int]:
    usage = payload.get("usage") or {}
    if not isinstance(usage, dict):
        return 0, 0
    return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)


@router.get("/models", summary="Models this device may call")
async def list_models(request: Request) -> Response:
    rt = ServerRuntime.of(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _error(exc.status, exc.message, exc.code)
    policy, _, _ = rt.policy_for(auth.device.user_id, auth.device.mode)
    routes = resolve_routes(policy, rt.provider_rows())
    data = [{"id": r["id"], "object": "model", "owned_by": "mindpool"} for r in routes]
    return JSONResponse({"object": "list", "data": data})


@router.post("/chat/completions", summary="Chat completion through the company gateway")
async def chat_completions(request: Request) -> Response:
    rt = ServerRuntime.of(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _error(exc.status, exc.message, exc.code)
    try:
        body = await request.json()
    except ValueError:
        return _error(400, "request body is not JSON", "bad_request")
    if not isinstance(body, dict):
        return _error(400, "request body must be an object", "bad_request")

    ticket = request.headers.get(TICKET_HEADER, "").strip()
    session = rt.store.session_for_ticket(ticket, auth.device.device_id) if ticket else None
    if session is None:
        # Fail closed: a model call must belong to a registered work session.
        return _error(403, "work session is not registered", "session_not_registered")

    policy, _, dept = rt.policy_for(auth.device.user_id, auth.device.mode)
    requested = str(body.get("model") or "")
    rows = rt.provider_rows()
    routes = {r["id"]: r for r in resolve_routes(policy, rows)}
    route = routes.get(requested)
    if route is not None and requested == AUTO_MODEL and "auto" in route:
        route = routes[pick_auto(route, body)]
    if route is None:
        return _error(400, f"公司没有开放模型 {requested}，请换一个模型", "model_not_allowed")

    if policy.calls_per_minute > 0:
        count = await asyncio.to_thread(
            rt.cluster.hit, f"u{auth.device.user_id}:{auth.device.mode}"
        )
        if count > policy.calls_per_minute:
            return _error(400, "调用太频繁，请稍等一分钟再试", "rate_limited")

    if policy.daily_token_quota > 0:
        # Work and personal mode each have their own daily quota.
        used = rt.store.daily_tokens(rt.today(), user_id=auth.device.user_id, mode=auth.device.mode)
        if used >= policy.daily_token_quota:
            # 400, not 429 or 403: model clients retry a 429 over and over, and
            # Octop shows any 401/403 as "check your API key". A 400 reaches the
            # employee as "模型调用失败：<this message>".
            return _error(400, "今天的 AI 额度已用完，明天零点后自动恢复", "quota_exceeded")

    if dept is not None and dept.config.monthly_token_quota > 0:
        spent = rt.store.daily_tokens(rt.month_first(), department_id=dept.group_id)
        if spent >= dept.config.monthly_token_quota:
            return _error(
                400,
                f"部门“{dept.name}”本月的 AI 额度已用完，请联系部门主管或管理员",
                "department_quota_exceeded",
            )

    company_quota = rt.company_quota().monthly_token_quota
    if company_quota > 0 and rt.store.daily_tokens(rt.month_first()) >= company_quota:
        return _error(
            400,
            "公司本月的 AI 总额度已用完，请联系管理员",
            "company_quota_exceeded",
        )

    candidates = [
        c
        for c in channels(route, rt.breaker)
        if (p := next((x for x in rows if x.name == c["provider"]), None)) is not None and p.api_key
    ]
    if not candidates:
        return _error(503, "upstream provider is not configured", "upstream_missing")

    notices: dict[str, str] = {}
    try:
        checked = await asyncio.to_thread(
            rt.dlp.check_call,
            body,
            session_id=str(session.get("session_id") or ""),
            device_id=auth.device.device_id,
        )
        if checked is not None and checked.hits:
            fresh = await asyncio.to_thread(rt.dlp.record, checked, auth.device, session)
            if fresh:
                notices[DLP_HEADER] = notice_header(fresh)
    except Exception:
        # Nothing goes to a model unchecked, or without the event being kept.
        logger.exception("mindpool gateway: content check failed")
        return _error(
            400, "公司的敏感内容检查暂时不能用，内容没有发给模型，请联系管理员", "dlp_unavailable"
        )
    if checked is not None:
        if blocked := checked.at("block"):
            return _error(400, refusal(blocked), "dlp_blocked")
        body = checked.body

    stream = bool(body.get("stream"))
    client = rt.http()
    dept_id = dept.group_id if dept else ""
    for i, cand in enumerate(candidates):
        last = i == len(candidates) - 1
        provider = next(p for p in rows if p.name == cand["provider"])
        url, headers = chat_endpoint(provider, cand["model"])
        upstream_body = dict(body)
        upstream_body["model"] = cand["model"]
        if stream:
            opts = dict(upstream_body.get("stream_options") or {})
            opts["include_usage"] = True
            upstream_body["stream_options"] = opts
        meter = _Meter(rt, auth.device, cand, session, dept_id)
        if not stream:
            try:
                resp = await client.post(url, json=upstream_body, headers=headers)
            except httpx.HTTPError as exc:
                rt.breaker.fail(cand["provider"], str(exc))
                logger.warning("mindpool gateway: upstream %s failed: %s", cand["provider"], exc)
                if not last:
                    meter.finish(f"failover_{cause(None, exc)}")
                    continue
                meter.finish("upstream_error")
                return _error(502, "upstream request failed", "upstream_error")
            if resp.status_code in RETRYABLE and not last:
                rt.breaker.fail(cand["provider"], f"HTTP {resp.status_code}")
                meter.finish(f"failover_{cause(resp.status_code)}")
                continue
            if resp.status_code < 400:
                rt.breaker.ok(cand["provider"])
            try:
                payload = resp.json()
            except ValueError:
                payload = {}
            if isinstance(payload, dict):
                meter.add(*_usage_of(payload))
                if resp.status_code < 400:
                    payload["model"] = requested
            meter.finish("ok" if resp.status_code < 400 else f"http_{resp.status_code}")
            return JSONResponse(status_code=resp.status_code, content=payload, headers=notices)

        req = client.build_request("POST", url, json=upstream_body, headers=headers)
        try:
            upstream = await client.send(req, stream=True)
        except httpx.HTTPError as exc:
            rt.breaker.fail(cand["provider"], str(exc))
            logger.warning("mindpool gateway: upstream %s failed: %s", cand["provider"], exc)
            if not last:
                meter.finish(f"failover_{cause(None, exc)}")
                continue
            meter.finish("upstream_error")
            return _error(502, "upstream request failed", "upstream_error")
        if upstream.status_code >= 400:
            raw = await upstream.aread()
            await upstream.aclose()
            if upstream.status_code in RETRYABLE and not last:
                rt.breaker.fail(cand["provider"], f"HTTP {upstream.status_code}")
                meter.finish(f"failover_{cause(upstream.status_code)}")
                continue
            meter.finish(f"http_{upstream.status_code}")
            return Response(
                content=raw,
                status_code=upstream.status_code,
                media_type=upstream.headers.get("content-type", "application/json"),
            )
        rt.breaker.ok(cand["provider"])
        return StreamingResponse(
            _relay_sse(upstream, meter, requested),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", **notices},
        )
    return _error(502, "upstream request failed", "upstream_error")


async def _relay_sse(
    upstream: httpx.Response, meter: _Meter, model_id: str
) -> AsyncIterator[bytes]:
    status = "ok"
    try:
        async for line in upstream.aiter_lines():
            if line.startswith("data:"):
                data = line[5:].strip()
                if data and data != "[DONE]":
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        chunk = None
                    if isinstance(chunk, dict):
                        meter.add(*_usage_of(chunk))
                        chunk["model"] = model_id
                        line = "data: " + json.dumps(chunk, ensure_ascii=False)
            yield (line + "\n").encode("utf-8")
    except httpx.HTTPError:
        status = "stream_error"
        raise
    finally:
        await upstream.aclose()
        meter.finish(status)


class _Meter:
    def __init__(
        self,
        rt: ServerRuntime,
        device: Device,
        route: dict[str, Any],
        session: dict[str, Any],
        department_id: str,
    ):
        self._rt = rt
        self._session = session
        self._device = device
        self._department_id = department_id
        self._route = route
        self._t0 = time.monotonic()
        self._in = 0
        self._out = 0
        self._done = False

    def add(self, input_tokens: int, output_tokens: int) -> None:
        # Streamed usage arrives once, in the last chunk; keep the largest seen.
        self._in = max(self._in, input_tokens)
        self._out = max(self._out, output_tokens)

    def finish(self, status: str) -> None:
        if self._done:
            return
        self._done = True
        try:
            self._rt.store.record_gateway_call(
                user_id=self._device.user_id,
                device_id=self._device.device_id,
                model=self._route["id"],
                provider=self._route["provider"],
                upstream_model=self._route["model"],
                input_tokens=self._in,
                output_tokens=self._out,
                latency_ms=int((time.monotonic() - self._t0) * 1000),
                status=status,
                session_id=str(self._session.get("session_id", "")),
                project_alias=str(self._session.get("project_alias", "")),
                department_id=self._department_id,
                day=self._rt.today(),
                mode=self._device.mode,
            )
            self._rt.check_quotas(self._device.user_id, self._device.mode)
        except Exception:
            logger.exception("mindpool gateway: could not record usage")
