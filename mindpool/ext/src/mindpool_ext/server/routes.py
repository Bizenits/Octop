"""Server-role HTTP routes: enrollment, device sync, and admin."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from octop.api.deps import current_user
from octop.infra.errors import ErrorCode, OctopError

from .. import catalog as company_catalog
from ..records_shape import Redactor, shape_record
from ..version import product_version
from .access import admin_user
from .analysis import AnalysisSettings, profile
from .auth import DeviceAuthError, authenticate_device
from .changes import note_changes
from .policy import (
    PersonalPolicy,
    WorkPolicy,
    build_bundle,
    connector_kinds,
    resolve_routes,
    server_chat_models,
)
from .runtime import ServerRuntime
from .store import ENROLL_TTL_SECONDS, now

GATEWAY_PATH = "/api/mindpool/gw/v1"
POLL_INTERVAL_SECONDS = 5
MAX_EVENTS_PER_CALL = 500
MAX_RECORDS_PER_CALL = 100

router = APIRouter(prefix="/api/mindpool", tags=["mindpool"])

# Public start is unauthenticated; keep a crude per-IP cap so it cannot fill the table.
_START_WINDOW = 600
_START_MAX = 30
_starts: dict[str, list[float]] = {}


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _device_error(exc: DeviceAuthError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


# ── Enrollment (device side, no Octop login) ─────────────────────────────────


class EnrollStartBody(BaseModel):
    name: str = Field(default="", max_length=120, description="Computer name shown to the user.")
    os: str = Field(default="", max_length=60)
    client_version: str = Field(default="", max_length=40)
    instance_id: str = Field(default="", max_length=80)
    mode: Literal["work", "personal"] = Field(
        default="work", description="Which mode on the computer is connecting."
    )
    redirect_uri: str = Field(
        default="",
        max_length=300,
        description=(
            "Optional loopback address on the asking computer "
            "(http://127.0.0.1:<port>/...). Approval sends the browser there."
        ),
    )

    @field_validator("redirect_uri")
    @classmethod
    def _loopback_only(cls, v: str) -> str:
        if not v:
            return v
        parts = urlsplit(v)
        if (
            parts.scheme != "http"
            or parts.hostname not in ("127.0.0.1", "localhost", "::1")
            or not parts.port
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise ValueError("redirect_uri must be http://127.0.0.1:<port>/path")
        return v


@router.post("/enroll/start", summary="Start device enrollment (device code flow)")
async def enroll_start(body: EnrollStartBody, request: Request) -> dict[str, Any]:
    host = request.client.host if request.client else ""
    t = time.monotonic()
    recent = [x for x in _starts.get(host, []) if t - x < _START_WINDOW]
    if len(recent) >= _START_MAX:
        raise HTTPException(status_code=429, detail="too many enrollment requests")
    _starts[host] = [*recent, t]
    info = body.model_dump(exclude={"redirect_uri"})
    device_code, user_code, expires_at = _rt(request).store.start_enrollment(
        info, body.redirect_uri
    )
    path = f"/mindpool/enroll?code={user_code}"
    return {
        "device_code": device_code,
        "user_code": user_code,
        "verification_path": path + ("&sso=1" if body.redirect_uri else ""),
        "expires_at": expires_at,
        "expires_in": ENROLL_TTL_SECONDS,
        "interval": POLL_INTERVAL_SECONDS,
    }


class EnrollPollBody(BaseModel):
    device_code: str = Field(min_length=16, max_length=200)
    confirm: str = Field(default="", max_length=200)


@router.post("/enroll/poll", summary="Poll an enrollment; returns the device token once approved")
async def enroll_poll(body: EnrollPollBody, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    status, device, token = rt.store.poll_enrollment(body.device_code, body.confirm)
    if device is None or token is None:
        return {"status": status}
    return {
        "status": "approved",
        "device_token": token,
        "device": device.public(),
        "user": {"id": device.user_id, "label": rt.user_label(device.user_id)},
    }


# ── Enrollment (signed-in user approves) ─────────────────────────────────────


@router.get("/enroll/lookup", summary="Look up a pending enrollment by its user code")
async def enroll_lookup(
    code: str, request: Request, user: Any = Depends(current_user)
) -> dict[str, Any]:
    row = _rt(request).store.get_enrollment_by_user_code(code)
    if row is None:
        raise OctopError(ErrorCode.NOT_FOUND, "code not found", status=404)
    status = str(row["status"])
    if status == "pending" and int(row["expires_at"]) < now():
        status = "expired"
    return {
        "user_code": row["user_code"],
        "status": status,
        "device": row["device"],
        "expires_at": row["expires_at"],
        "sso": bool(row.get("redirect_uri")),
        "you": {"id": user.id, "label": user.label},
    }


class EnrollDecisionBody(BaseModel):
    user_code: str = Field(min_length=4, max_length=20)
    approve: bool = True


@router.post("/enroll/decide", summary="Approve or deny a pending enrollment as yourself")
async def enroll_decide(
    body: EnrollDecisionBody, request: Request, user: Any = Depends(current_user)
) -> dict[str, str]:
    store = _rt(request).store
    status, confirm = store.decide_enrollment(body.user_code, user.id, body.approve)
    if status == "not_found":
        raise OctopError(ErrorCode.NOT_FOUND, "code not found", status=404)
    out = {"status": status}
    if confirm:
        row = store.get_enrollment_by_user_code(body.user_code) or {}
        query = urlencode({"code": row.get("user_code", ""), "confirm": confirm})
        out["redirect"] = f"{row.get('redirect_uri', '')}?{query}"
    return out


# ── Device sync (device token) ───────────────────────────────────────────────


@router.get("/device/bundle", summary="Work configuration bundle for this device")
async def device_bundle(request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    policy, version, dept, sources = rt.explain_policy(auth.device.user_id, auth.device.mode)
    bundle = build_bundle(
        policy,
        version,
        rt.provider_rows(),
        GATEWAY_PATH,
        user_id=auth.device.user_id,
        company_knowledge=rt.knowledge.settings().work_tools,
    )
    bundle["device"] = auth.device.public()
    bundle["user"] = {"id": auth.device.user_id, "label": rt.user_label(auth.device.user_id)}
    bundle["department"] = dept.name if dept else ""
    # Where the department-level settings came from, so the employee can see why; a
    # change there alone also gives the bundle a new revision.
    bundle["sources"] = sources
    raw = bundle["revision"] + json.dumps(sources, sort_keys=True, ensure_ascii=False)
    bundle["revision"] = hashlib.sha256(raw.encode()).hexdigest()[:16]
    bundle["server_version"] = product_version()
    return bundle


class DeviceEvent(BaseModel):
    local_id: str = Field(min_length=1, max_length=80)
    ts: int = 0
    kind: str = Field(default="usage", max_length=40)
    level: str = Field(default="metadata", max_length=20)
    payload: dict[str, Any] = Field(default_factory=dict)


class DeviceEventsBody(BaseModel):
    events: list[DeviceEvent] = Field(default_factory=list, max_length=MAX_EVENTS_PER_CALL)


_SUMMARY_ONLY_FIELDS = ("title",)


@router.post("/device/events", summary="Report usage events from a work instance")
async def device_events(body: DeviceEventsBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    policy, _ = rt.policy(auth.device.mode)
    titles_ok = policy.record_level != "metadata" and _uploads_records(policy)
    events = []
    for ev in body.events:
        d = ev.model_dump()
        if not titles_ok:
            # Keep only what the policy allows, whatever the device sent.
            d["payload"] = {k: v for k, v in d["payload"].items() if k not in _SUMMARY_ONLY_FIELDS}
            d["level"] = "metadata"
        events.append(d)
    added = rt.store.add_events(
        user_id=auth.device.user_id, device_id=auth.device.device_id, events=events
    )
    return {"accepted": len(events), "added": added}


def _uploads_records(policy: WorkPolicy) -> bool:
    return not isinstance(policy, PersonalPolicy) or policy.upload_records


class SessionBody(BaseModel):
    session_id: str = Field(
        min_length=8, max_length=80, description="Opaque id chosen by the device."
    )
    project_alias: str = Field(
        default="", max_length=40, description="De-identified project label, never a path."
    )


@router.post("/device/sessions", summary="Register a work session and get a call ticket")
async def device_register_session(body: SessionBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    ticket, expires_at = rt.store.register_session(auth.device, body.session_id, body.project_alias)
    return {"ticket": ticket, "expires_at": expires_at}


class DeviceRecordsBody(BaseModel):
    records: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_RECORDS_PER_CALL)


@router.post("/device/records", summary="Upload work records (one per AI turn)")
async def device_records(body: DeviceRecordsBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    policy, _ = rt.policy(auth.device.mode)
    if not _uploads_records(policy):
        # Personal mode with record collection off: the server keeps nothing.
        return {"accepted": 0, "added": 0}
    redactor = Redactor(policy.redact_patterns)
    shaped = []
    for raw in body.records:
        rid = str(raw.get("record_id") or "")
        if not rid or len(rid) > 80:
            continue
        # Shape again here: the policy may have changed since the device built it,
        # and a device must never store more than the company allows.
        rec = shape_record(raw, policy.record_level)
        rec["record_id"] = rid
        rec["ts"] = int(raw.get("ts") or now())
        shaped.append(redactor.record(rec))
    added = rt.store.add_records(
        user_id=auth.device.user_id, device_id=auth.device.device_id, records=shaped
    )
    rt.maybe_purge_records()
    return {"accepted": len(body.records), "added": added}


class ConsentBody(BaseModel):
    version: int = Field(ge=1)


@router.post("/device/consent", summary="Record that the employee confirmed the notice")
async def device_consent(body: ConsentBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    rt.store.add_consent(
        user_id=auth.device.user_id, device_id=auth.device.device_id, version=body.version
    )
    return {"ok": True}


# ── The signed-in user's own work records ────────────────────────────────────


def page(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, 200)), max(0, offset)


@router.get("/me/records", summary="My work records, newest first")
async def my_records(
    request: Request,
    project: str = "",
    q: str = "",
    limit: int = 50,
    offset: int = 0,
    user: Any = Depends(current_user),
) -> list[dict[str, Any]]:
    lim, off = page(limit, offset)
    return _rt(request).store.list_records(
        user_id=int(user.id), project=project, q=q, limit=lim, offset=off
    )


@router.get("/me/records/{record_id:path}", summary="One of my work records")
async def my_record(
    record_id: str, request: Request, user: Any = Depends(current_user)
) -> dict[str, Any]:
    rec = _rt(request).store.get_record(record_id)
    if rec is None or rec["user_id"] != int(user.id):
        raise OctopError(ErrorCode.NOT_FOUND, "record not found", status=404)
    return rec


# ── The signed-in user's own devices ─────────────────────────────────────────


@router.get("/me/devices", summary="My enrolled work devices")
async def my_devices(request: Request, user: Any = Depends(current_user)) -> list[dict[str, Any]]:
    return [d.public() for d in _rt(request).store.list_devices(user_id=user.id)]


@router.post("/me/devices/{device_id}/revoke", summary="Revoke one of my devices")
async def revoke_my_device(
    device_id: str, request: Request, user: Any = Depends(current_user)
) -> dict[str, bool]:
    store = _rt(request).store
    if not any(d.device_id == device_id for d in store.list_devices(user_id=user.id)):
        raise OctopError(ErrorCode.NOT_FOUND, "device not found", status=404)
    return {"revoked": store.revoke_device(device_id)}


# ── Admin ────────────────────────────────────────────────────────────────────

admin = APIRouter(prefix="/api/mindpool/admin", tags=["mindpool"])


@admin.get("/devices", summary="All enrolled work devices")
async def admin_devices(request: Request, _: Any = Depends(admin_user)) -> list[dict[str, Any]]:
    rt = _rt(request)
    labels: dict[int, str] = {}
    out = []
    for d in rt.store.list_devices():
        if not d.user_id:
            continue  # what is left after an employee's data was deleted
        if d.user_id not in labels:
            labels[d.user_id] = rt.user_label(d.user_id)
        out.append({**d.public(), "user_label": labels[d.user_id]})
    return out


@admin.post("/devices/{device_id}/revoke", summary="Revoke a device")
async def admin_revoke(
    device_id: str, request: Request, _: Any = Depends(admin_user)
) -> dict[str, bool]:
    return {"revoked": _rt(request).store.revoke_device(device_id)}


@admin.get("/policy", summary="The work policy and the models it resolves to")
async def admin_get_policy(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    rt = _rt(request)
    policy, version = rt.policy()
    rows = rt.provider_rows()
    return {
        "version": version,
        "policy": policy.model_dump(),
        "resolved_models": resolve_routes(policy, rows),
        "available_models": [
            {"provider": m["provider_name"], "model": m["model"], "name": m.get("name")}
            for m in server_chat_models(rows)
        ],
        "connector_kinds": connector_kinds(),
    }


@admin.put("/policy", summary="Replace the work policy")
async def admin_put_policy(
    body: WorkPolicy, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    old, _ = rt.policy()
    # Employees confirm again whenever what is recorded or what they were told changes.
    if (
        body.record_level != old.record_level or body.notice_text != old.notice_text
    ) and body.notice_version <= old.notice_version:
        body.notice_version = old.notice_version + 1
    version = rt.store.put_policy(body.model_dump(), user.id)
    return {"version": version, "policy": body.model_dump()}


@admin.get("/policy/personal", summary="The personal-mode policy")
async def admin_get_personal_policy(
    request: Request, _: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    policy, version = rt.policy("personal")
    rows = rt.provider_rows()
    return {
        "version": version,
        "policy": policy.model_dump(),
        "resolved_models": resolve_routes(policy, rows),
        "available_models": [
            {"provider": m["provider_name"], "model": m["model"], "name": m.get("name")}
            for m in server_chat_models(rows)
        ],
        "users": _user_choices(rt),
    }


@admin.put("/policy/personal", summary="Replace the personal-mode policy")
async def admin_put_personal_policy(
    body: PersonalPolicy, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    old, _ = rt.policy("personal")
    assert isinstance(old, PersonalPolicy)
    changed = (
        body.record_level != old.record_level
        or body.notice_text != old.notice_text
        or body.upload_records != old.upload_records
    )
    if changed and body.notice_version <= old.notice_version:
        body.notice_version = old.notice_version + 1
    version = rt.store.put_policy(body.model_dump(), user.id, name="personal")
    return {"version": version, "policy": body.model_dump()}


def _user_choices(rt: Any) -> list[dict[str, Any]]:
    """People who enrolled a device, for picking own-key grants."""
    seen: dict[int, dict[str, Any]] = {}
    for d in rt.store.list_devices():
        if d.user_id and d.user_id not in seen:
            seen[d.user_id] = {"id": d.user_id, "label": rt.user_label(d.user_id)}
    return sorted(seen.values(), key=lambda u: str(u["label"]))


@admin.get("/usage", summary="Usage per user and model: gateway calls and own-key calls")
async def admin_usage(
    request: Request, days: int = 7, _: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    days = max(1, min(days, 90))
    since = now() - days * 86400
    rows = [{**r, "own_key": False} for r in rt.store.usage_by_user(since)]
    rows += [{**r, "own_key": True} for r in rt.store.own_key_usage(since)]
    labels: dict[int, str] = {}
    for r in rows:
        uid = int(r["user_id"])
        if uid not in labels:
            labels[uid] = rt.user_label(uid)
        r["user_label"] = labels[uid]
    return {"days": days, "rows": rows}


@admin.get("/sessions", summary="Registered work sessions")
async def admin_sessions(request: Request, _: Any = Depends(admin_user)) -> list[dict[str, Any]]:
    rt = _rt(request)
    rows = rt.store.list_sessions()
    labels: dict[int, str] = {}
    for r in rows:
        uid = int(r["user_id"])
        if uid not in labels:
            labels[uid] = rt.user_label(uid)
        r["user_label"] = labels[uid]
    return rows


@admin.get("/events", summary="Recent usage events reported by work instances")
async def admin_events(
    request: Request, limit: int = 100, _: Any = Depends(admin_user)
) -> list[dict[str, Any]]:
    rt = _rt(request)
    events = rt.store.list_events(limit=max(1, min(limit, 500)))
    labels: dict[int, str] = {}
    for e in events:
        uid = int(e["user_id"])
        if uid not in labels:
            labels[uid] = rt.user_label(uid)
        e["user_label"] = labels[uid]
    return events


@admin.get("/records", summary="Work records of everyone (or one person)")
async def admin_records(
    request: Request,
    user_id: int | None = None,
    project: str = "",
    q: str = "",
    limit: int = 50,
    offset: int = 0,
    viewer: Any = Depends(admin_user),
) -> list[dict[str, Any]]:
    rt = _rt(request)
    rt.maybe_purge_records()
    lim, off = page(limit, offset)
    rows = rt.store.list_records(user_id=user_id, project=project, q=q, limit=lim, offset=off)
    rt.store.log_record_view(
        viewer_id=int(viewer.id), owner_id=user_id or 0, record_id="", action="list"
    )
    labels: dict[int, str] = {}
    for r in rows:
        uid = int(r["user_id"])
        if uid not in labels:
            labels[uid] = rt.user_label(uid)
        r["user_label"] = labels[uid]
    return rows


@admin.get("/records/{record_id:path}", summary="One work record (the view is logged)")
async def admin_record(
    record_id: str, request: Request, viewer: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    rec = rt.store.get_record(record_id)
    if rec is None:
        raise OctopError(ErrorCode.NOT_FOUND, "record not found", status=404)
    rt.store.log_record_view(
        viewer_id=int(viewer.id), owner_id=rec["user_id"], record_id=record_id, action="open"
    )
    rec["user_label"] = rt.user_label(rec["user_id"])
    rec["citations"] = rt.ops.cite_known([c["title"] for c in rec.get("citations") or []])
    return rec


@admin.get("/record-views", summary="Who looked at work records")
async def admin_record_views(
    request: Request, limit: int = 100, _: Any = Depends(admin_user)
) -> list[dict[str, Any]]:
    rt = _rt(request)
    rows = rt.store.list_record_views(limit=max(1, min(limit, 500)))
    for r in rows:
        r["viewer_label"] = rt.user_label(int(r["viewer_id"]))
        r["owner_label"] = rt.user_label(int(r["owner_id"])) if int(r["owner_id"]) else ""
    return rows


@admin.get("/consents", summary="Who confirmed the work-record notice, and which version")
async def admin_consents(
    request: Request, limit: int = 200, _: Any = Depends(admin_user)
) -> list[dict[str, Any]]:
    rt = _rt(request)
    rows = rt.store.list_consents(limit=max(1, min(limit, 1000)))
    for r in rows:
        r["user_label"] = rt.user_label(int(r["user_id"]))
    return rows


# ── Knowledge and capability (analysis.py) ───────────────────────────────────


def _since(days: int) -> int:
    return now() - max(1, min(days, 366)) * 86400


@admin.get("/analysis", summary="Analysis settings, models to pick from, recent runs")
async def admin_analysis(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    rt = _rt(request)
    an = rt.analyzer
    return {
        "settings": an.settings().model_dump(),
        "models": [
            {"provider": m["provider_name"], "model": m["model"], "name": m.get("name")}
            for m in server_chat_models(rt.provider_rows())
        ],
        "running": an.running,
        "pending": len(an.store.pending_records(5000)),
        "runs": an.store.runs(),
    }


@admin.put("/analysis", summary="Change analysis settings")
async def admin_put_analysis(
    body: AnalysisSettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    if body.enabled and not body.model:
        raise HTTPException(422, "pick a model before turning analysis on")
    rt.analyzer.save_settings(body, int(user.id))
    return body.model_dump()


@admin.post("/analysis/run", summary="Analyse new work records now")
async def admin_run_analysis(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    started = _rt(request).analyzer.kick("manual")
    return {"started": started}


class KnowledgePatch(BaseModel):
    title: str | None = Field(default=None, max_length=80)
    content: str | None = Field(default=None, max_length=8000)
    tags: list[str] | None = Field(default=None, max_length=5)
    kind: str | None = Field(default=None, pattern="^(knowledge|practice|prompt|template)$")
    group_ids: list[str] | None = Field(
        default=None, max_length=200, description="User groups that may find it; empty: everyone."
    )
    status: str | None = Field(default=None, pattern="^(pending|approved|rejected)$")


@admin.get("/knowledge", summary="Knowledge items found in work records")
async def admin_knowledge(
    request: Request, status: str = "", _: Any = Depends(admin_user)
) -> list[dict[str, Any]]:
    rt = _rt(request)
    rows = rt.analyzer.store.knowledge(status=status)
    labels: dict[int, str] = {}
    for r in rows:
        uid = int(r["user_id"])
        if uid not in labels:
            labels[uid] = rt.user_label(uid)
        r["user_label"] = labels[uid]
    return rows


@admin.patch("/knowledge/{kid}", summary="Edit, approve or reject a knowledge item")
async def admin_patch_knowledge(
    kid: str, body: KnowledgePatch, request: Request, user: Any = Depends(admin_user)
) -> dict[str, bool]:
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if not fields:
        return {"updated": False}
    updated = _rt(request).analyzer.store.update_knowledge(kid, int(user.id), **fields)
    if updated:
        note_changes({}, fields)
    return {"updated": updated}


@admin.get("/knowledge/export", summary="Approved knowledge as Markdown")
async def admin_export_knowledge(request: Request, _: Any = Depends(admin_user)) -> Any:
    from fastapi.responses import PlainTextResponse

    names = {"knowledge": "知识", "practice": "做法", "prompt": "提问方式", "template": "模板"}
    parts = ["# 公司知识沉淀\n"]
    for r in _rt(request).analyzer.store.knowledge(status="approved", limit=5000):
        tags = " ".join(f"`{t}`" for t in r["tags"])
        parts.append(
            f"## {r['title']}\n\n类型：{names.get(r['kind'], r['kind'])}  {tags}\n\n{r['content']}\n"
        )
    return PlainTextResponse(
        "\n".join(parts),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mindpool-knowledge.md"'},
    )


def profile_for(rt: ServerRuntime, user_id: int, days: int, mode: str = "") -> dict[str, Any]:
    since = _since(days)
    store = rt.analyzer.store
    records = store.records_for(user_id, since, mode)
    ids = {r["id"] for r in records}
    p = profile(
        records,
        [a for a in store.assessments_for(user_id, since) if not mode or a["record_id"] in ids],
        store.approved_counts(since).get(user_id, 0),
    )
    p.update({"user_id": user_id, "user_label": rt.user_label(user_id), "days": days})
    p.update(store.knowledge_use(user_id, since))
    return p


@router.get("/me/profile", summary="My work profile")
async def my_profile(
    request: Request, days: int = 30, user: Any = Depends(current_user)
) -> dict[str, Any]:
    return profile_for(_rt(request), int(user.id), days)


def people_overview(
    rt: ServerRuntime, days: int, user_ids: set[int] | None = None
) -> dict[str, Any]:
    """Work at a glance per person; ``user_ids`` limits it to a department's work mode."""
    since = _since(days)
    store = rt.analyzer.store
    records = store.records_for(None, since, "" if user_ids is None else "work")
    scores = store.assessments_for(None, since)
    if user_ids is not None:
        records = [r for r in records if int(r["user_id"]) in user_ids]
        ids = {r["id"] for r in records}
        scores = [a for a in scores if a["record_id"] in ids]
    approved = store.approved_counts(since)
    by_user: dict[int, dict[str, Any]] = {}
    daily: dict[str, dict[str, int]] = {}
    for r in records:
        uid = int(r["user_id"])
        row = by_user.setdefault(
            uid,
            {
                "user_id": uid,
                "records": 0,
                "tokens": 0,
                "files": 0,
                "reverted": 0,
                "days": set(),
                "projects": set(),
            },
        )
        day = time.strftime("%Y-%m-%d", time.gmtime(int(r["ts"])))
        row["records"] += 1
        row["tokens"] += int(r["tokens"] or 0)
        row["files"] += int(r["file_count"] or 0)
        row["reverted"] += 1 if r["outcome"] == "reverted" else 0
        row["days"].add(day)
        row["projects"].add(r["project_name"] or r["project_alias"] or "")
        d = daily.setdefault(day, {"records": 0, "tokens": 0, "people": 0})
        d["records"] += 1
        d["tokens"] += int(r["tokens"] or 0)
    people_by_day: dict[str, set[int]] = {}
    for r in records:
        people_by_day.setdefault(time.strftime("%Y-%m-%d", time.gmtime(int(r["ts"]))), set()).add(
            int(r["user_id"])
        )
    for day, ppl in people_by_day.items():
        daily[day]["people"] = len(ppl)
    score_by_user: dict[int, list[int]] = {}
    for a in scores:
        score_by_user.setdefault(int(a["user_id"]), []).append(int(a["score"]))
    rows = []
    for uid, row in by_user.items():
        sc = score_by_user.get(uid, [])
        rows.append(
            {
                "user_id": uid,
                "user_label": rt.user_label(uid),
                "records": row["records"],
                "active_days": len(row["days"]),
                "projects": len([p for p in row["projects"] if p]),
                "tokens": row["tokens"],
                "files": row["files"],
                "reverted": row["reverted"],
                "scored": len(sc),
                "avg_score": round(sum(sc) / len(sc), 2) if sc else None,
                "knowledge_approved": approved.get(uid, 0),
            }
        )
    rows.sort(key=lambda r: r["records"], reverse=True)
    return {
        "days": days,
        "people": rows,
        "daily": [{"day": k, **v} for k, v in sorted(daily.items())],
    }


@admin.get("/profiles", summary="Everyone's work at a glance")
async def admin_profiles(
    request: Request, days: int = 30, viewer: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    out = people_overview(rt, days)
    rt.store.log_record_view(viewer_id=int(viewer.id), owner_id=0, record_id="", action="profiles")
    return out


@admin.get("/profiles/{user_id}", summary="One person's work profile (the view is logged)")
async def admin_profile(
    user_id: int, request: Request, days: int = 30, viewer: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    rt.store.log_record_view(
        viewer_id=int(viewer.id), owner_id=user_id, record_id="", action="profile"
    )
    return profile_for(rt, user_id, days)


# ── Company catalog of skill packages and experts (../catalog.py) ────────────


def _catalog_entries(rt: ServerRuntime, user_id: int) -> list[dict[str, Any]]:
    """Catalog entries for this person: everyone's, and their departments' own."""
    mine = {d.group_id for d in rt.departments.of_user(user_id)}
    return [e for e in rt.store.catalog() if rt.ops.visible(e, mine)]


def _catalog_items(rt: ServerRuntime, user_id: int | None = None) -> list[dict[str, Any]]:
    """Published entries that still exist, with name, description and content hash."""
    items = []
    stages = rt.ops.stages()
    evals = rt.ops.last_evals() if user_id is None else {}
    for entry in rt.store.catalog() if user_id is None else _catalog_entries(rt, user_id):
        try:
            meta, files = company_catalog.read_item(rt.server, entry["kind"], entry["ref_id"])
        except LookupError:
            continue
        items.append(
            {
                "kind": entry["kind"],
                "ref_id": entry["ref_id"],
                "required": entry["required"],
                "note": entry["note"],
                "group_ids": entry["group_ids"],
                "name": meta.get("name", ""),
                "description": meta.get("description", ""),
                "hash": company_catalog.content_hash(files, meta),
                "files": len(files),
                "size": sum(len(d) for _, d in files),
                "updated_at": entry["updated_at"],
                "stage": stages.get((entry["kind"], entry["ref_id"]), {}).get("stage", "official"),
            }
        )
        if user_id is None:
            st = stages.get((entry["kind"], entry["ref_id"])) or {}
            items[-1]["pilot_group_ids"] = st.get("pilot_group_ids", [])
            items[-1]["last_eval"] = evals.get((entry["kind"], entry["ref_id"]))
    items.sort(key=lambda i: (not i["required"], i["name"]))
    return items


@router.get("/device/catalog", summary="Skill packages and experts the company publishes")
async def device_catalog(request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    items = _catalog_items(rt, auth.device.user_id)
    if auth.device.mode == "work":
        items += [
            {
                **entry,
                "name": meta["name"],
                "description": meta["description"],
                "files": len(files),
                "size": sum(len(d) for _, d in files),
            }
            for entry, meta, files in rt.twins.catalog_for(auth.device.user_id)
        ]
    return {"items": [{k: v for k, v in i.items() if k != "group_ids"} for i in items]}


@router.get("/device/catalog/{kind}/{ref_id}", summary="Files of one published catalog item")
async def device_catalog_bundle(kind: str, ref_id: str, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return _device_error(exc)
    if auth.device.mode == "work":
        for entry, meta, files in rt.twins.catalog_for(auth.device.user_id):
            if (kind, ref_id) == (entry["kind"], entry["ref_id"]):
                return company_catalog.encode_bundle(kind, ref_id, meta, files)
    entries = _catalog_entries(rt, auth.device.user_id)
    if not any(e["kind"] == kind and e["ref_id"] == ref_id for e in entries):
        return JSONResponse(status_code=404, content={"message": "not in the company catalog"})
    try:
        meta, files = company_catalog.read_item(rt.server, kind, ref_id)
        return company_catalog.encode_bundle(kind, ref_id, meta, files)
    except LookupError:
        return JSONResponse(status_code=404, content={"message": "not found"})
    except ValueError as exc:
        return JSONResponse(status_code=413, content={"message": str(exc)})


@admin.get("/catalog", summary="The company catalog and what can be added to it")
async def admin_catalog(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    rt = _rt(request)
    services = rt.server.services
    return {
        "items": _catalog_items(rt),
        "groups": [{"id": d.group_id, "name": d.name} for d in rt.departments.all()],
        "available": {
            "skill_package": [
                {"ref_id": r.id, "name": r.name, "description": r.description}
                for r in services.skill_package_repo.list_all()
            ],
            "expert": [
                {"ref_id": r.id, "name": r.name, "description": r.description}
                for r in services.published_expert_repo.list_all()
            ],
        },
    }


class CatalogEntry(BaseModel):
    required: bool = Field(default=False, description="Installed on every work instance.")
    note: str = Field(default="", max_length=500)
    group_ids: list[str] = Field(
        default_factory=list, max_length=200, description="User groups it is for; empty: everyone."
    )


@admin.put(
    "/catalog/{kind}/{ref_id}", summary="Publish a skill package or expert to work instances"
)
async def admin_put_catalog(
    kind: str,
    ref_id: str,
    body: CatalogEntry,
    request: Request,
    user: Any = Depends(admin_user),
) -> dict[str, Any]:
    rt = _rt(request)
    if kind not in company_catalog.KINDS:
        raise HTTPException(422, f"kind must be one of {company_catalog.KINDS}")
    try:
        company_catalog.read_item(rt.server, kind, ref_id)
    except LookupError:
        raise HTTPException(
            404, "no such skill package or published expert on this server"
        ) from None
    rt.store.put_catalog(kind, ref_id, body.required, body.note, int(user.id), body.group_ids)
    note_changes({}, body.model_dump())
    return {"items": _catalog_items(rt)}


@admin.delete("/catalog/{kind}/{ref_id}", summary="Stop publishing a catalog item")
async def admin_delete_catalog(
    kind: str, ref_id: str, request: Request, _: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    rt.store.delete_catalog(kind, ref_id)
    rt.ops.forget_item(kind, ref_id)
    return {"items": _catalog_items(rt)}
