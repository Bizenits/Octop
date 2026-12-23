"""Routes of the live view: a work computer pushes its running conversations, and the
same employee watches (and can stop) them on the company web page."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from octop.api.deps import current_user

from .auth import DeviceAuthError, authenticate_device
from .live import LiveError
from .runtime import ServerRuntime

mine = APIRouter(prefix="/api/mindpool/me/live", tags=["mindpool"])
device = APIRouter(prefix="/api/mindpool/device", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _refuse(exc: LiveError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": str(exc)})


class LiveBody(BaseModel):
    sessions: list[dict[str, Any]] = Field(
        default_factory=list, max_length=50, description="Conversations that moved lately."
    )


class StopBody(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    thread_id: str = Field(min_length=1, max_length=200)


@device.post("/live", summary="This computer's running conversations, for its owner's web page")
async def device_live(body: LiveBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return JSONResponse(
            status_code=exc.status, content={"code": exc.code, "message": exc.message}
        )
    try:
        return rt.live.push(auth.device, body.sessions)
    except LiveError as exc:
        return _refuse(exc)


@mine.get("", summary="My work computers' running conversations")
async def my_live(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    return _rt(request).live.mine(int(user.id))


@mine.post("/stop", summary="Ask my computer to stop a running turn")
async def stop(body: StopBody, request: Request, user: Any = Depends(current_user)) -> Any:
    try:
        _rt(request).live.request_stop(int(user.id), body.device_id, body.thread_id)
    except LiveError as exc:
        return _refuse(exc)
    return {"requested": True}
