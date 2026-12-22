"""Content check, audit search, spot checks, duties and two-step verification."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from octop.api.deps import current_user

from .access import DUTIES, AccessError, DutySettings, MfaSettings, admin_user
from .changes import note
from .dlp import EXAMPLE_RULES, SETTINGS_NAME, Checker, DlpSettings
from .routes import page
from .runtime import ServerRuntime
from .spotcheck import SpotCheckError, SpotCheckSettings

admin = APIRouter(prefix="/api/mindpool/admin", tags=["mindpool"])
mine = APIRouter(prefix="/api/mindpool/me", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


# ── Content check: rules ─────────────────────────────────────────────────────


@admin.get("/dlp", summary="Content-check rules, and whether they are ready")
async def admin_dlp(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    return {
        **_rt(request).dlp.public_settings(),
        "example_rules": [r.model_dump() for r in EXAMPLE_RULES],
    }


@admin.put("/dlp", summary="Replace the content-check rules")
async def admin_put_dlp(
    body: DlpSettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    rt.store.put_policy(body.model_dump(), int(user.id), name=SETTINGS_NAME)
    return rt.dlp.public_settings()


class DlpTestBody(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    rules: DlpSettings = Field(description="Rules to try, saved or not.")


@admin.post("/dlp/test", summary="Try rules on a text; nothing is saved")
async def admin_dlp_test(body: DlpTestBody, _: Any = Depends(admin_user)) -> dict[str, Any]:
    try:
        checked = await asyncio.to_thread(Checker(body.rules.rules).check, {"text": body.text})
    except TimeoutError:
        raise HTTPException(422, "有一条规则的表达式太慢，换一种写法") from None
    return {
        "blocked": bool(checked.at("block")),
        "text": checked.body["text"],
        "hits": [
            {"rule": h.rule.name, "level": h.rule.level, "hits": h.count}
            for h in checked.hits.values()
        ],
    }


# ── Content check: events ────────────────────────────────────────────────────

LevelFilter = Literal["", "block", "mask", "remind"]
StatusFilter = Literal["", "open", "appealed", "allowed", "upheld"]


@admin.get("/dlp/events", summary="What the content check found; the view is logged")
async def admin_dlp_events(
    request: Request,
    user_id: int | None = None,
    level: LevelFilter = "",
    status: StatusFilter = "",
    since: int = 0,
    until: int = 0,
    limit: int = 50,
    offset: int = 0,
    viewer: Any = Depends(admin_user),
) -> dict[str, Any]:
    rt = _rt(request)
    rt.maybe_purge_records()
    lim, off = page(limit, offset)
    rt.store.log_record_view(
        viewer_id=int(viewer.id), owner_id=user_id or 0, record_id="", action="dlp"
    )
    return rt.dlp.events(
        user_id=user_id,
        level=level,
        status=status,
        since=since,
        until=until,
        limit=lim,
        offset=off,
    )


class DecideBody(BaseModel):
    allow: bool = Field(description="Let this conversation past this rule for 7 days.")
    note: str = Field(default="", max_length=500, description="Shown to the employee.")


@admin.post("/dlp/events/{event_id}/decide", summary="Decide an event or an appeal")
async def admin_dlp_decide(
    event_id: str, body: DecideBody, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    event = rt.dlp.get(event_id)
    if event is None:
        raise HTTPException(404, "event not found")
    if int(event["user_id"]) == int(user.id):
        raise HTTPException(400, "不能复核自己的事件，请由另一位审计员处理")
    if event["background"]:
        raise HTTPException(400, "后台调用的命中不能放行，请处理原来那个对话的记录")
    rt.dlp.decide(event_id, int(user.id), body.allow, body.note.strip())
    note("status", "allowed" if body.allow else "upheld", event["status"])
    if body.note.strip():
        note("notes", body.note)
    return rt.dlp.get(event_id) or {}


@mine.get("/dlp", summary="What the content check found in my own calls")
async def my_dlp_events(
    request: Request, limit: int = 20, offset: int = 0, user: Any = Depends(current_user)
) -> dict[str, Any]:
    lim, off = page(limit, offset)
    found = _rt(request).dlp.events(user_id=int(user.id), limit=lim, offset=off)
    for r in found["rows"]:
        r.pop("decided_by_label")  # employees see the decision, not who made it
        r.pop("decided_by")
    found.pop("waiting")
    return found


class AppealBody(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


@mine.post("/dlp/{event_id}/appeal", summary="Ask for a second look at a blocked or masked text")
async def my_dlp_appeal(
    event_id: str, body: AppealBody, request: Request, user: Any = Depends(current_user)
) -> dict[str, bool]:
    if not _rt(request).dlp.appeal(event_id, int(user.id), body.reason.strip()):
        raise HTTPException(409, "这一条已经申诉过、处理过，或不能申诉")
    return {"appealed": True}


# ── Audit search ─────────────────────────────────────────────────────────────


@admin.get("/audit", summary="Search changes, views, deletions, confirmations and Octop's log")
async def admin_audit(
    request: Request,
    kind: Literal["", "change", "view", "erasure", "consent", "system"] = "",
    actor: int | None = None,
    subject: int | None = None,
    action: str = "",
    since: int = 0,
    until: int = 0,
    limit: int = 50,
    offset: int = 0,
    _: Any = Depends(admin_user),
) -> dict[str, Any]:
    lim, off = page(limit, offset)
    rt = _rt(request)
    found = rt.audit.search(
        kind=kind,
        actor=actor,
        subject=subject,
        action=action,
        since=since,
        until=until,
        limit=lim,
        offset=off,
    )
    found["people"] = [
        {"id": u.id, "label": rt.user_label(u.id)}
        for u in rt.server.services.user_repo.list(include_disabled=True)
    ]
    return found


# ── Spot checks ──────────────────────────────────────────────────────────────


@admin.get("/spot-checks", summary="Monthly spot checks and their settings")
async def admin_spot_checks(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    rt = _rt(request)
    return {"settings": rt.spot_checks.settings().model_dump(), "checks": rt.spot_checks.list()}


@admin.put("/spot-checks/settings", summary="Change how the monthly sample is drawn")
async def admin_put_spot_checks(
    body: SpotCheckSettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    _rt(request).store.put_policy(body.model_dump(), int(user.id), name="spotcheck")
    return body.model_dump()


class DrawBody(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


@admin.post("/spot-checks", summary="Draw a month's sample now")
async def admin_draw(
    body: DrawBody, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    checks = _rt(request).spot_checks
    try:
        check_id = checks.create(body.month, int(user.id))
    except SpotCheckError as exc:
        raise HTTPException(400, str(exc)) from None
    note("month", body.month)
    return checks.get(check_id) or {}


@admin.get("/spot-checks/{check_id}", summary="One month's sample")
async def admin_spot_check(
    check_id: str, request: Request, _: Any = Depends(admin_user)
) -> dict[str, Any]:
    found = _rt(request).spot_checks.get(check_id)
    if found is None:
        raise HTTPException(404, "spot check not found")
    return found


class MarkBody(BaseModel):
    result: Literal["", "ok", "issue"]
    note: str = Field(default="", max_length=1000)


@admin.put("/spot-checks/{check_id}/items/{item_id}", summary="Mark one sampled record")
async def admin_mark(
    check_id: str, item_id: str, body: MarkBody, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    if body.result == "issue" and not body.note.strip():
        raise HTTPException(422, "标为有问题时请写明问题")
    checks = _rt(request).spot_checks
    if not checks.mark(check_id, item_id, body.result, body.note.strip(), int(user.id)):
        raise HTTPException(404, "item not found")
    note("result", body.result)
    return checks.get(check_id) or {}


@admin.get("/spot-checks/{check_id}/report", summary="The month's report as Markdown")
async def admin_spot_report(
    check_id: str, request: Request, _: Any = Depends(admin_user)
) -> Response:
    found = _rt(request).spot_checks.report(check_id)
    if found is None:
        raise HTTPException(404, "spot check not found")
    month, text = found
    return Response(
        text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="spot-check-{month}.md"'},
    )


# ── Duties and two-step verification ─────────────────────────────────────────


@admin.get("/access", summary="Duties, a change waiting for confirmation, two-step verification")
async def admin_access(request: Request, user: Any = Depends(admin_user)) -> dict[str, Any]:
    return _rt(request).access.view(user)


@admin.put("/access/mfa", summary="Require two-step verification of local admins")
async def admin_put_mfa(
    body: MfaSettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    access = _rt(request).access
    try:
        access.save_mfa(body, user)
    except AccessError as exc:
        raise HTTPException(400, str(exc)) from None
    return access.view(user)


@admin.put("/access/duties", summary="Change duties; waits for a second person once separated")
async def admin_put_duties(
    body: DutySettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    access = _rt(request).access
    try:
        applied = access.save_duties(body, user)
    except AccessError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"applied": applied, **access.view(user)}


class ConfirmBody(BaseModel):
    ts: int = Field(description="``ts`` of the proposal that was read.")


@admin.post("/access/duties/confirm", summary="Confirm another duty's proposed change")
async def admin_confirm_duties(
    body: ConfirmBody, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    access = _rt(request).access
    try:
        access.confirm(user, body.ts)
    except AccessError as exc:
        raise HTTPException(400, str(exc)) from None
    return access.view(user)


@admin.delete("/access/duties/proposal", summary="Drop a proposed change")
async def admin_drop_proposal(request: Request, user: Any = Depends(admin_user)) -> dict[str, Any]:
    access = _rt(request).access
    access.withdraw(int(user.id))
    return access.view(user)


@mine.get("/access", summary="Which admin duties I hold, and whether I must add two-step sign-in")
async def my_access(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    access = _rt(request).access
    real = access.account(user)
    s = access.duties()
    return {
        "duties": [d for d in DUTIES if d in access.of(real)],
        "separated": s.enabled,
        "needs_mfa": access.lacks_mfa(real),
    }
