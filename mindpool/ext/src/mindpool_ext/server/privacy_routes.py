"""Admin: see and delete what the server holds about one employee (privacy.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .access import admin_user
from .changes import note
from .runtime import ServerRuntime

admin = APIRouter(prefix="/api/mindpool/admin/privacy", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _login_name(rt: ServerRuntime, user_id: int) -> str:
    """The name to type; people whose account is gone are called ``#<id>``."""
    row = rt.server.services.user_repo.get(user_id)
    return str(row.username) if row is not None else f"#{user_id}"


@admin.get("", summary="People to choose from, and past deletions")
async def privacy_overview(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    rt = _rt(request)
    ids = {u.id for u in rt.server.services.user_repo.list(include_disabled=True)}
    ids |= {d.user_id for d in rt.store.list_devices() if d.user_id}
    erasures = rt.privacy.erasures()
    for e in erasures:
        e["done_by_label"] = rt.user_label(int(e["done_by"]))
    return {
        "users": sorted(
            (
                {
                    "id": uid,
                    "label": rt.user_label(uid),
                    "username": _login_name(rt, uid),
                    "active": rt.user_active(uid),
                }
                for uid in ids
            ),
            key=lambda u: str(u["label"]),
        ),
        "erasures": erasures,
    }


@admin.get("/{user_id}", summary="How much the server holds about one person")
async def privacy_counts(
    user_id: int, request: Request, _: Any = Depends(admin_user)
) -> dict[str, int]:
    return _rt(request).privacy.counts(user_id)


class EraseBody(BaseModel):
    confirm: str = Field(max_length=200, description="The person's login name, typed again.")
    drop_adopted: bool = Field(
        default=False,
        description="Also delete knowledge adopted from their work instead of only unlinking it.",
    )


@admin.post("/{user_id}/erase", summary="Delete one person's data; cannot be undone")
async def privacy_erase(
    user_id: int, body: EraseBody, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    if user_id <= 0 or body.confirm.strip() != _login_name(rt, user_id):
        raise HTTPException(422, "输入的登录名和要删除的员工不一致")
    if rt.analyzer.running or rt.twins.running(user_id):
        raise HTTPException(409, "正在分析工作记录，等它结束再删除")
    rt.store.drop_record_bodies(user_id)  # bodies kept outside the database
    counts = rt.privacy.erase(
        user_id, rt.user_label(user_id), int(user.id), drop_adopted=body.drop_adopted
    )
    rt.collab.purge_orphans()  # the archived files of the deleted rows
    note("drop_adopted", body.drop_adopted)
    return {"counts": counts}
