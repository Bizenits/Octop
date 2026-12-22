"""Routes of batch 12: organization sync, leavers, health, and the device's quick check."""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .access import admin_user
from .auth import DeviceAuthError, authenticate_device
from .health import client_versions, health
from .orgsync import DirectoryError, FileDirectory, OrgSyncSettings
from .runtime import ServerRuntime

admin = APIRouter(prefix="/api/mindpool/admin", tags=["mindpool-admin"])
device = APIRouter(prefix="/api/mindpool", tags=["mindpool"])

# How often a computer asks; the client waits this long between checks.
STATUS_INTERVAL = 20


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def config_epoch(rt: ServerRuntime, user_id: int) -> str:
    """Changes whenever anything a bundle is built from changes for this person."""
    with rt.server.services.db.connect() as conn:
        parts = [
            conn.execute("SELECT COALESCE(MAX(updated_at), 0) AS n FROM mindpool_policies"),
            conn.execute("SELECT COALESCE(MAX(updated_at), 0) AS n FROM mindpool_departments"),
            conn.execute("SELECT COALESCE(MAX(updated_at), 0) AS n FROM mindpool_catalog"),
            conn.execute("SELECT COALESCE(MAX(updated_at), 0) AS n FROM user_group"),
        ]
        stamps = [str(dict(c.fetchone())["n"]) for c in parts]
        own = conn.execute(
            "SELECT updated_at FROM mindpool_person_exceptions WHERE user_id = ?", (user_id,)
        ).fetchone()
    # A person exception: changed, removed, or past its last day.
    exc = rt.departments.store.exception(user_id) if own else None
    stamps.append(f"{dict(own)['updated_at']}:{exc.active(rt.today())}" if own and exc else "-")
    groups = sorted(rt.server.services.repos.user_group_member_repo.group_ids_for_user(user_id))
    raw = "|".join([*stamps, ",".join(groups)])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


@device.get(
    "/device/status",
    summary="Quick check: is this computer still allowed, and did its settings change",
)
async def device_status(request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return JSONResponse(
            status_code=exc.status, content={"code": exc.code, "message": exc.message}
        )
    return {
        "status": "active",
        "epoch": config_epoch(rt, auth.device.user_id),
        "interval": STATUS_INTERVAL,
    }


# ── organization sync ────────────────────────────────────────────────────────


@admin.get("/org", summary="Organization sync: settings, last runs, leavers")
async def org_view(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    rt = _rt(request)
    uploaded = rt.orgsync.uploaded()
    return {
        "settings": rt.orgsync.public_settings(),
        "runs": rt.orgsync.runs(),
        "uploaded": (
            {"departments": len(uploaded.departments), "people": len(uploaded.people)}
            if uploaded
            else None
        ),
        "synced_groups": len(rt.orgsync.synced_groups()),
    }


@admin.put("/org", summary="Save organization sync settings")
async def org_save(
    body: OrgSyncSettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    rt.orgsync.save_settings(body, int(user.id))
    return rt.orgsync.public_settings()


@admin.post("/org/file", summary="Upload the organization as a file (source: file)")
async def org_upload(
    body: FileDirectory, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    rt.orgsync.upload(body, int(user.id))
    return {"departments": len(body.departments), "people": len(body.people)}


class RunBody(BaseModel):
    dry_run: bool = Field(default=True, description="Only show what would change.")


@admin.post("/org/run", summary="Sync now, or preview what a sync would change")
async def org_run(
    body: RunBody, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    try:
        return await _rt(request).orgsync.run(dry_run=body.dry_run, user_id=int(user.id))
    except DirectoryError as exc:
        raise HTTPException(409, str(exc)) from exc


@admin.get("/leavers", summary="People who left, and who can take over from them")
async def leavers(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    rt = _rt(request)
    users = rt.server.services.user_repo.list()
    return {
        "leavers": rt.orgsync.leavers(),
        "people": [
            {"id": int(u.id), "label": str(getattr(u, "display_name", None) or u.username)}
            for u in users
        ],
    }


class OffboardBody(BaseModel):
    successor_id: int = Field(
        default=0, ge=0, description="Who takes over the digital twin; 0: freeze it."
    )


@admin.post(
    "/leavers/{user_id}/offboard",
    summary="Offboard: disable the account, revoke computers, freeze the twin",
)
async def offboard(
    user_id: int, body: OffboardBody, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    try:
        return await _rt(request).orgsync.offboard(user_id, body.successor_id, by=int(user.id))
    except DirectoryError as exc:
        raise HTTPException(400, str(exc)) from exc


@admin.post("/leavers/{user_id}/keep", summary="Keep the account: the person did not leave")
async def keep(user_id: int, request: Request, user: Any = Depends(admin_user)) -> dict[str, bool]:
    _rt(request).orgsync.keep(user_id, int(user.id))
    return {"ok": True}


# ── health ───────────────────────────────────────────────────────────────────


@admin.get("/health", summary="System health and client versions")
async def system_health(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    return health(_rt(request))


@admin.get("/versions", summary="Client versions on active computers")
async def versions(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    return client_versions(_rt(request))
