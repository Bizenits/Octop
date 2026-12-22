"""Routes of batch 14: feedback, overview, catalog stages, evaluations, skill sharing."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import catalog as company_catalog
from .access import admin_user
from .auth import DeviceAuthError, authenticate_device
from .ops import MAX_CASES, OpsError, OpsSettings
from .runtime import ServerRuntime

admin = APIRouter(prefix="/api/mindpool/admin", tags=["mindpool-admin"])
device = APIRouter(prefix="/api/mindpool", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _device_error(exc: DeviceAuthError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


def _refuse(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"message": message})


# ── device ───────────────────────────────────────────────────────────────────


class FeedbackBody(BaseModel):
    thread_id: str = Field(min_length=1, max_length=200)
    turn_at: int = Field(ge=0)
    rating: str = Field(pattern="^(up|down|none)$")
    comment: str = Field(default="", max_length=2000)
    question: str = Field(default="", max_length=4000)
    answer: str = Field(default="", max_length=4000)
    project_name: str = Field(default="", max_length=200)
    agent_name: str = Field(default="", max_length=200)


@device.post("/device/feedback", summary="Rate an answer (work mode)")
async def device_feedback(body: FeedbackBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    if auth.device.mode != "work":
        return _refuse("只有工作模式的回答可以评价给公司", 409)
    try:
        return rt.ops.add_feedback(
            user_id=auth.device.user_id, device_id=auth.device.device_id, **body.model_dump()
        )
    except OpsError as exc:
        return _refuse(str(exc))


class FeedbackQuery(BaseModel):
    thread_ids: list[str] = Field(default_factory=list, max_length=200)


@device.post("/device/feedback/mine", summary="This computer's ratings of these conversations")
async def device_feedback_mine(body: FeedbackQuery, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    return {"items": rt.ops.my_feedback(auth.device.device_id, body.thread_ids)}


class SubmitBody(BaseModel):
    bundle: dict[str, Any]
    note: str = Field(default="", max_length=2000)


@device.post("/device/skills/submit", summary="Share a skill package with the company")
async def device_submit_skill(body: SubmitBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    if auth.device.mode != "work":
        return _refuse("只有工作模式可以把技能分享给公司", 409)
    try:
        return rt.ops.submit_skill(
            auth.device.user_id, auth.device.device_id, body.bundle, body.note
        )
    except OpsError as exc:
        return _refuse(str(exc))


@device.get("/device/skills/submissions", summary="What I shared and how it was reviewed")
async def device_my_submissions(request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    return {"items": rt.ops.submissions(user_id=auth.device.user_id)}


# ── admin: overview, settings ────────────────────────────────────────────────


@admin.get("/overview", summary="How the company uses Mindpool, by day")
async def overview(request: Request, days: int = 30, _: Any = Depends(admin_user)) -> Any:
    return _rt(request).ops.overview(days)


@admin.get("/ops", summary="Settings of feedback, evaluations and skill sharing")
async def ops_settings(request: Request, _: Any = Depends(admin_user)) -> Any:
    return _rt(request).ops.settings().model_dump()


@admin.put("/ops", summary="Save settings of feedback, evaluations and skill sharing")
async def put_ops_settings(
    body: OpsSettings, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    rt.ops.save_settings(body, int(user.id))
    return rt.ops.settings().model_dump()


# ── admin: feedback ledger ───────────────────────────────────────────────────


@admin.get("/feedback", summary="Ratings of answers, newest first")
async def feedback(
    request: Request,
    status: str = "",
    rating: str = "",
    limit: int = 200,
    _: Any = Depends(admin_user),
) -> Any:
    return {"items": _rt(request).ops.feedback(status, rating, limit)}


class HandleBody(BaseModel):
    status: str = Field(pattern="^(open|handled)$")
    note: str = Field(default="", max_length=2000)


@admin.post("/feedback/{fid}", summary="Mark a rating handled, with a note")
async def handle_feedback(
    fid: str, body: HandleBody, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    rt.ops.handle_feedback(fid, body.status, body.note, int(user.id))
    return {"ok": True}


# ── admin: catalog stages and evaluations ───────────────────────────────────


def _check_item(rt: ServerRuntime, kind: str, ref_id: str) -> None:
    if kind not in company_catalog.KINDS:
        raise HTTPException(422, f"kind must be one of {company_catalog.KINDS}")
    try:
        company_catalog.read_item(rt.server, kind, ref_id)
    except LookupError:
        raise HTTPException(404, "no such skill package or published expert") from None


@admin.get("/catalog/{kind}/{ref_id}/quality", summary="Stage, evaluation set and runs of an item")
async def item_quality(
    kind: str, ref_id: str, request: Request, _: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    _check_item(rt, kind, ref_id)
    return {
        "stage": rt.ops.stage_of(kind, ref_id),
        "cases": rt.ops.cases(kind, ref_id),
        "runs": rt.ops.eval_runs(kind, ref_id),
        "running": rt.ops.evaluating(kind, ref_id),
        "settings": rt.ops.settings().model_dump(),
    }


class StageBody(BaseModel):
    stage: str = Field(pattern="^(pilot|official)$")
    pilot_group_ids: list[str] = Field(default_factory=list, max_length=200)


@admin.put("/catalog/{kind}/{ref_id}/stage", summary="Put an item in pilot or make it official")
async def put_stage(
    kind: str, ref_id: str, body: StageBody, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    _check_item(rt, kind, ref_id)
    try:
        return rt.ops.set_stage(kind, ref_id, body.stage, body.pilot_group_ids, int(user.id))
    except OpsError as exc:
        return _refuse(str(exc))


class Case(BaseModel):
    question: str = Field(max_length=4000)
    must_include: list[str] = Field(default_factory=list, max_length=20)
    must_not: list[str] = Field(default_factory=list, max_length=20)


class CasesBody(BaseModel):
    cases: list[Case] = Field(default_factory=list, max_length=MAX_CASES)


@admin.put("/catalog/{kind}/{ref_id}/cases", summary="Replace the evaluation set of an item")
async def put_cases(
    kind: str, ref_id: str, body: CasesBody, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    _check_item(rt, kind, ref_id)
    try:
        cases = rt.ops.put_cases(kind, ref_id, [c.model_dump() for c in body.cases], int(user.id))
    except OpsError as exc:
        return _refuse(str(exc))
    return {"cases": cases}


@admin.post("/catalog/{kind}/{ref_id}/eval", summary="Run the evaluation set now")
async def run_eval(
    kind: str, ref_id: str, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    _check_item(rt, kind, ref_id)
    try:
        return {"run_id": rt.ops.start_eval(kind, ref_id, int(user.id))}
    except OpsError as exc:
        return _refuse(str(exc))


# ── admin: skill submissions ────────────────────────────────────────────────


@admin.get("/skill-submissions", summary="Skill packages employees shared")
async def submissions(request: Request, status: str = "", _: Any = Depends(admin_user)) -> Any:
    return {"items": _rt(request).ops.submissions(status)}


@admin.get("/skill-submissions/{sid}", summary="One shared skill package with its files")
async def submission(sid: str, request: Request, _: Any = Depends(admin_user)) -> Any:
    sub = _rt(request).ops.submission(sid)
    if sub is None:
        raise HTTPException(404, "not found")
    sub.pop("bundle", None)
    return sub


class ApproveBody(BaseModel):
    group_ids: list[str] = Field(default_factory=list, max_length=200)
    required: bool = False
    note: str = Field(default="", max_length=2000)
    stage: str = Field(default="official", pattern="^(pilot|official)$")


@admin.post("/skill-submissions/{sid}/approve", summary="Publish a shared skill package")
async def approve(
    sid: str, body: ApproveBody, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    if body.stage == "pilot" and not body.group_ids:
        return _refuse("试点至少选一个部门")
    try:
        return rt.ops.approve(sid, int(user.id), **body.model_dump())
    except OpsError as exc:
        return _refuse(str(exc))


class RejectBody(BaseModel):
    note: str = Field(default="", max_length=2000)


@admin.post("/skill-submissions/{sid}/reject", summary="Turn down a shared skill package")
async def reject(
    sid: str, body: RejectBody, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    try:
        return rt.ops.reject(sid, int(user.id), body.note)
    except OpsError as exc:
        return _refuse(str(exc))
