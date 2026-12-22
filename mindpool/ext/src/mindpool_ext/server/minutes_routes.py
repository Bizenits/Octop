"""Routes of Feishu Minutes: the employee connects their Feishu account, and a work-mode
computer brings in a minute's transcript by its link."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from octop.api.common.public_base import resolve_public_base
from octop.api.deps import current_user

from .auth import DeviceAuthError, authenticate_device
from .minutes import CALLBACK_PATH, PAGE_PATH, MinutesError
from .runtime import ServerRuntime

mine = APIRouter(prefix="/api/mindpool/me/feishu", tags=["mindpool"])
public = APIRouter(tags=["mindpool"])
device = APIRouter(prefix="/api/mindpool/device", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _refuse(exc: MinutesError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": str(exc)})


def _callback(request: Request) -> str:
    return f"{resolve_public_base(request)}{CALLBACK_PATH}"


@mine.get("", summary="Whether my Feishu account is connected for Minutes")
async def my_feishu(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    return _rt(request).minutes.status(int(user.id))


@mine.post("/authorize", summary="Where to sign in to Feishu to connect my account")
async def authorize(request: Request, user: Any = Depends(current_user)) -> Any:
    try:
        return {"url": _rt(request).minutes.authorize_url(int(user.id), _callback(request))}
    except MinutesError as exc:
        return _refuse(exc)


@mine.delete("", summary="Disconnect my Feishu account")
async def disconnect(request: Request, user: Any = Depends(current_user)) -> dict[str, bool]:
    return {"removed": _rt(request).minutes.disconnect(int(user.id))}


@public.get(CALLBACK_PATH, summary="Feishu sends the employee back here after they agree")
async def callback(request: Request, code: str = "", state: str = "") -> RedirectResponse:
    base = resolve_public_base(request)
    try:
        if not code or not state:
            raise MinutesError("飞书没有返回授权码，可能取消了授权")
        await _rt(request).minutes.finish(code, state, _callback(request))
    except MinutesError as exc:
        return RedirectResponse(f"{base}{PAGE_PATH}?error={quote(str(exc))}", status_code=302)
    return RedirectResponse(f"{base}{PAGE_PATH}?connected=1", status_code=302)


class MinuteBody(BaseModel):
    link: str = Field(min_length=1, max_length=500, description="The minute's page link.")


@device.post("/feishu/minutes", summary="A Feishu minute's transcript, read as the employee")
async def device_minute(body: MinuteBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return JSONResponse(
            status_code=exc.status, content={"code": exc.code, "message": exc.message}
        )
    if auth.device.mode != "work":
        return _refuse(MinutesError("飞书妙记只能在工作模式里导入", "wrong_mode", 409))
    try:
        found = await rt.minutes.transcript(auth.device.user_id, body.link)
    except MinutesError as exc:
        if exc.code == "feishu_not_connected":
            return JSONResponse(
                status_code=409,
                content={"code": exc.code, "message": str(exc), "page": PAGE_PATH},
            )
        return _refuse(exc)
    return found
