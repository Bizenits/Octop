"""Digital twins: the owner's page and the admin's side (twins.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from octop.api.deps import current_user

from .access import admin_user
from .changes import note_changes
from .runtime import ServerRuntime
from .twins import MAX_RECORDS, Kind, TwinError, TwinItem, TwinSettings, shareable

mine = APIRouter(prefix="/api/mindpool/me/twin", tags=["mindpool"])
admin = APIRouter(prefix="/api/mindpool/admin/twins", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _refuse(exc: TwinError) -> HTTPException:
    return HTTPException(400, str(exc))


def _my_view(rt: ServerRuntime, user_id: int) -> dict[str, Any]:
    twin = rt.twins.get(user_id)
    return {
        "enabled": rt.twins.settings().enabled,
        "running": rt.twins.running(user_id),
        "unread": rt.twins.unread_count(user_id),
        "twin": None
        if twin is None
        else {
            "name": twin["name"],
            "status": twin["status"],
            "on_my_computer": twin["on_my_computer"],
            "share": twin["share"],
            "shared_count": len(twin["shared_items"]),
            "refreshed_at": twin["refreshed_at"],
            "error": twin["error"],
        },
        "items": rt.twins.items(user_id),
    }


@mine.get("", summary="My digital twin and its items")
async def my_twin(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    return _my_view(_rt(request), int(user.id))


@mine.post("/refresh", summary="Read my new work records into my twin; starts it the first time")
async def refresh_twin(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    rt = _rt(request)
    try:
        rt.twins.start_refresh(int(user.id))
    except TwinError as exc:
        raise _refuse(exc) from exc
    return _my_view(rt, int(user.id))


@mine.get("/candidates", summary="My turns the next refresh would read, best scored first")
async def twin_candidates(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    rt = _rt(request)
    uid = int(user.id)
    twin = rt.twins.get(uid)
    rows = rt.twins.candidates(uid, twin["read_until"] if twin else 0)
    return {
        "min_score": rt.twins.settings().min_score,
        "limit": MAX_RECORDS,
        "candidates": [
            {
                "record_id": c["record_id"],
                "ts": c["ts"],
                "project": (c.get("project") or {}).get("name") or "",
                "question": str(c.get("question") or "")[:200],
                "score": c["score"],
                "task_type": c["task_type"],
                "skipped": c["skipped"],
                "eligible": c["eligible"],
            }
            for c in rows[:300]
        ],
    }


class Choice(BaseModel):
    use: bool


@mine.put("/candidates/{record_id:path}", summary="Keep one of my turns out of my twin, or not")
async def choose_candidate(
    record_id: str, body: Choice, request: Request, user: Any = Depends(current_user)
) -> dict[str, bool]:
    _rt(request).twins.choose(int(user.id), record_id[:200], body.use)
    return {"use": body.use}


class TwinPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    on_my_computer: bool | None = Field(
        default=None, description="Install it as an expert on my work-mode computers."
    )


@mine.patch("", summary="Rename my twin, or keep it off my computers")
async def patch_twin(
    body: TwinPatch, request: Request, user: Any = Depends(current_user)
) -> dict[str, Any]:
    rt = _rt(request)
    try:
        rt.twins.update(int(user.id), **body.model_dump(exclude_none=True))
    except TwinError as exc:
        raise _refuse(exc) from exc
    return _my_view(rt, int(user.id))


@mine.delete("", summary="Delete my twin and all its items")
async def delete_twin(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    rt = _rt(request)
    try:
        rt.twins.delete(int(user.id))
    except TwinError as exc:
        raise _refuse(exc) from exc
    return _my_view(rt, int(user.id))


@mine.post("/items", summary="Add an item myself")
async def add_twin_item(
    body: TwinItem, request: Request, user: Any = Depends(current_user)
) -> dict[str, Any]:
    rt = _rt(request)
    try:
        rt.twins.add_item(int(user.id), body)
    except TwinError as exc:
        raise _refuse(exc) from exc
    return _my_view(rt, int(user.id))


class TwinItemPatch(BaseModel):
    kind: Kind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=80)
    content: str | None = Field(default=None, min_length=1, max_length=8000)
    enabled: bool | None = None


@mine.patch("/items/{item_id}", summary="Correct an item or switch it off")
async def patch_twin_item(
    item_id: str, body: TwinItemPatch, request: Request, user: Any = Depends(current_user)
) -> dict[str, Any]:
    rt = _rt(request)
    try:
        found = rt.twins.update_item(int(user.id), item_id, **body.model_dump(exclude_none=True))
    except TwinError as exc:
        raise _refuse(exc) from exc
    if not found:
        raise HTTPException(404, "没有这一条")
    return _my_view(rt, int(user.id))


@mine.delete("/items/{item_id}", summary="Delete an item")
async def delete_twin_item(
    item_id: str, request: Request, user: Any = Depends(current_user)
) -> dict[str, Any]:
    rt = _rt(request)
    try:
        found = rt.twins.delete_item(int(user.id), item_id)
    except TwinError as exc:
        raise _refuse(exc) from exc
    if not found:
        raise HTTPException(404, "没有这一条")
    return _my_view(rt, int(user.id))


@mine.post("/share", summary="Ask to share my twin with colleagues")
async def share_twin(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    rt = _rt(request)
    try:
        rt.twins.request_share(int(user.id))
    except TwinError as exc:
        raise _refuse(exc) from exc
    return _my_view(rt, int(user.id))


@mine.delete("/share", summary="Stop sharing, or take the request back")
async def unshare_twin(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    rt = _rt(request)
    try:
        rt.twins.stop_share(int(user.id))
    except TwinError as exc:
        raise _refuse(exc) from exc
    return _my_view(rt, int(user.id))


# ── Admin ────────────────────────────────────────────────────────────────────


def _admin_view(rt: ServerRuntime) -> dict[str, Any]:
    """Who has a twin and its state; what it says is shown only one at a time, and logged."""
    return {
        "settings": rt.twins.settings().model_dump(),
        "model_ready": rt.twins.model_ready(),
        "groups": [{"id": d.group_id, "name": d.name} for d in rt.departments.all()],
        "users": [
            {"id": u.id, "label": rt.user_label(u.id)}
            for u in rt.server.services.user_repo.list(include_disabled=False)
        ],
        "twins": [
            {
                "user_id": t["user_id"],
                "user_label": rt.user_label(t["user_id"]),
                "user_active": rt.user_active(t["user_id"]),
                "name": t["name"],
                "status": t["status"],
                "share": t["share"],
                "requested": bool(t["request_items"]),
                "shared_groups": t["shared_groups"],
                "items": len(rt.twins.items(t["user_id"])),
                "successor_id": t["successor_id"],
                "successor_label": rt.user_label(t["successor_id"]) if t["successor_id"] else "",
                "tokens": t["tokens"],
                "refreshed_at": t["refreshed_at"],
            }
            for t in rt.twins.all()
        ],
    }


@admin.get("", summary="Digital twins: settings and who has one")
async def admin_twins(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    return _admin_view(_rt(request))


@admin.put("/settings", summary="Let employees build a digital twin")
async def admin_twin_settings(
    body: TwinSettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    rt.twins.save_settings(body, int(user.id))
    return _admin_view(rt)


@admin.get("/{user_id}", summary="What a twin would share or hand over; logged")
async def admin_twin(
    user_id: int, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    """Personal habits are never part of this, and an employee's twin that is
    neither offered for sharing nor frozen stays closed to admins."""
    rt = _rt(request)
    twin = rt.twins.get(user_id)
    if twin is None:
        raise HTTPException(404, "这位员工没有数字分身")
    if twin["request_items"]:
        items = twin["request_items"]
    elif twin["status"] == "frozen":
        items = shareable(rt.twins.items(user_id))
    elif twin["shared_items"]:
        items = twin["shared_items"]
    else:
        raise HTTPException(403, "本人没有申请分享，分身内容只有本人能看")
    rt.store.log_record_view(viewer_id=int(user.id), owner_id=user_id, record_id="", action="twin")
    return {"name": twin["name"], "items": items}


class ShareDecision(BaseModel):
    approve: bool
    group_ids: list[str] = Field(
        default_factory=list,
        max_length=200,
        description="User groups that get it; empty: everyone.",
    )


@admin.post("/{user_id}/share", summary="Approve or decline a sharing request")
async def admin_share_twin(
    user_id: int, body: ShareDecision, request: Request, _: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    try:
        rt.twins.decide_share(user_id, body.approve, body.group_ids)
        note_changes({}, body.model_dump())
    except TwinError as exc:
        raise _refuse(exc) from exc
    return _admin_view(rt)


class Handover(BaseModel):
    frozen: bool = Field(description="False: give the twin back to its owner.")
    successor_id: int = Field(default=0, ge=0, description="Who gets it; 0: nobody yet.")


@admin.post("/{user_id}/handover", summary="Freeze a leaver's twin and give it to a successor")
async def admin_hand_over_twin(
    user_id: int, body: Handover, request: Request, _: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    try:
        if body.frozen:
            rt.twins.hand_over(user_id, body.successor_id)
        else:
            rt.twins.unfreeze(user_id)
        note_changes({}, body.model_dump())
    except TwinError as exc:
        raise _refuse(exc) from exc
    return _admin_view(rt)
