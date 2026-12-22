"""Routes of batch 15: archives, team space, read-only links, server jobs, document sources."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from octop.api.deps import current_user

from .access import admin_user
from .auth import DeviceAuthError, authenticate_device
from .collab import MAX_FILES, CollabError, JobBody
from .docsources import SourceBody, SourceError
from .runtime import ServerRuntime

admin = APIRouter(prefix="/api/mindpool/admin", tags=["mindpool-admin"])
router = APIRouter(prefix="/api/mindpool", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _refuse(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"message": message})


def _file_response(name: str, data: bytes) -> Response:
    disposition = f"attachment; filename*=UTF-8''{quote(name.rsplit('/', 1)[-1])}"
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff"},
    )


# ── device: archive results ──────────────────────────────────────────────────


class ArchiveFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    data: str = Field(description="Base64.")


class ArchiveBody(BaseModel):
    title: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    project_name: str = Field(default="", max_length=200)
    team: bool = Field(default=False, description="Also put it in my departments' team space.")
    files: list[ArchiveFile] = Field(min_length=1, max_length=MAX_FILES)


@router.post("/device/archives", summary="Archive result files of a project on the company server")
async def device_archive(body: ArchiveBody, request: Request) -> Any:
    rt = _rt(request)
    try:
        auth = authenticate_device(request, rt)
    except DeviceAuthError as exc:
        return JSONResponse(
            status_code=exc.status, content={"code": exc.code, "message": exc.message}
        )
    if auth.device.mode != "work":
        return _refuse("只有工作模式的成果可以归档到公司", 409)
    try:
        a = rt.collab.create_archive(
            user_id=auth.device.user_id,
            device_id=auth.device.device_id,
            title=body.title,
            note=body.note,
            project_name=body.project_name,
            team=body.team,
            files=[f.model_dump() for f in body.files],
        )
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    return {"id": a["id"], "files": len(a["files"]), "team": a["team"]}


# ── the signed-in employee ──────────────────────────────────────────────────


@router.get("/me/archives", summary="My archived results, with their links")
async def my_archives(request: Request, user: Any = Depends(current_user)) -> Any:
    return {"items": _rt(request).collab.mine(int(user.id))}


@router.get("/space/archives", summary="Results colleagues put in my departments' team space")
async def team_space(request: Request, user: Any = Depends(current_user)) -> Any:
    return {"items": _rt(request).collab.team(int(user.id))}


def _readable(rt: ServerRuntime, aid: str, user_id: int) -> dict[str, Any]:
    a = rt.collab.archive(aid)
    if a is None or not rt.collab.can_read(a, user_id):
        raise CollabError("找不到这份归档", 404)
    return a


@router.get("/archives/{aid}", summary="One archive I own or my team shares")
async def archive(aid: str, request: Request, user: Any = Depends(current_user)) -> Any:
    rt = _rt(request)
    try:
        a = _readable(rt, aid, int(user.id))
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    rt.collab.note_view(a, int(user.id), "archive-open")
    return a


@router.get("/archives/{aid}/files/{n}", summary="Download one archived file")
async def archive_file(
    aid: str, n: int, request: Request, user: Any = Depends(current_user)
) -> Any:
    rt = _rt(request)
    try:
        a = _readable(rt, aid, int(user.id))
        name, data = rt.collab.file(a, n)
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    rt.collab.note_view(a, int(user.id), "archive-download")
    return _file_response(name, data)


class TeamBody(BaseModel):
    team: bool


@router.put("/me/archives/{aid}/team", summary="Put an archive in or out of my team space")
async def set_team(
    aid: str, body: TeamBody, request: Request, user: Any = Depends(current_user)
) -> Any:
    try:
        return _rt(request).collab.set_team(aid, int(user.id), body.team)
    except CollabError as exc:
        return _refuse(str(exc), exc.status)


class LinkBody(BaseModel):
    days: int = Field(default=7, ge=1, le=90)


@router.post("/me/archives/{aid}/links", summary="A read-only link for signed-in colleagues")
async def make_link(
    aid: str, body: LinkBody, request: Request, user: Any = Depends(current_user)
) -> Any:
    try:
        token = _rt(request).collab.make_link(aid, int(user.id), body.days)
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    return {"token": token, "path": f"/mindpool/shared/{token}", "days": body.days}


@router.delete("/me/archives/{aid}/links", summary="Revoke every link of an archive")
async def revoke_links(aid: str, request: Request, user: Any = Depends(current_user)) -> Any:
    try:
        return {"revoked": _rt(request).collab.revoke_links(aid, int(user.id))}
    except CollabError as exc:
        return _refuse(str(exc), exc.status)


@router.delete("/me/archives/{aid}", summary="Delete one of my archives")
async def delete_archive(aid: str, request: Request, user: Any = Depends(current_user)) -> Any:
    try:
        _rt(request).collab.delete(aid, int(user.id))
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    return {"ok": True}


@router.get("/shared/{token}", summary="An archive by its read-only link (sign-in required)")
async def shared(token: str, request: Request, user: Any = Depends(current_user)) -> Any:
    rt = _rt(request)
    try:
        a = rt.collab.by_link(token)
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    rt.collab.note_view(a, int(user.id), "archive-link", token)
    a.pop("group_ids", None)
    return {**a, "owner": int(a["user_id"]) == int(user.id)}


@router.get("/shared/{token}/files/{n}", summary="Download a file by its read-only link")
async def shared_file(
    token: str, n: int, request: Request, user: Any = Depends(current_user)
) -> Any:
    rt = _rt(request)
    try:
        a = rt.collab.by_link(token)
        name, data = rt.collab.file(a, n)
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    rt.collab.note_view(a, int(user.id), "archive-link-download")
    return _file_response(name, data)


# ── admin: archives (auditors) ───────────────────────────────────────────────


@admin.get(
    "/archives", summary="All archived results with file names (opening a file is the logged view)"
)
async def admin_archives(request: Request, _: Any = Depends(admin_user)) -> Any:
    return {"items": _rt(request).collab.all()}


@admin.get("/archives/{aid}/files/{n}", summary="Download an archived file (the view is logged)")
async def admin_archive_file(
    aid: str, n: int, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    a = rt.collab.archive(aid)
    if a is None:
        return _refuse("找不到这份归档", 404)
    try:
        name, data = rt.collab.file(a, n)
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    rt.store.log_record_view(
        viewer_id=int(user.id),
        owner_id=int(a["user_id"]),
        record_id=f"archive:{aid}",
        action="open",
    )
    return _file_response(name, data)


# ── admin: server jobs ───────────────────────────────────────────────────────


@admin.get("/jobs", summary="Scheduled jobs the server runs")
async def jobs(request: Request, _: Any = Depends(admin_user)) -> Any:
    rt = _rt(request)
    return {
        "items": rt.collab.jobs(),
        "groups": [{"id": d.group_id, "name": d.name} for d in rt.departments.all()],
        "robots": len(rt.alerts.settings().robots),
        "model_ready": rt.twins.model_ready(),
    }


@admin.post("/jobs", summary="Add a scheduled job")
async def add_job(body: JobBody, request: Request, user: Any = Depends(admin_user)) -> Any:
    return _rt(request).collab.save_job(body, int(user.id))


@admin.put("/jobs/{jid}", summary="Change a scheduled job")
async def put_job(
    jid: str, body: JobBody, request: Request, user: Any = Depends(admin_user)
) -> Any:
    try:
        return _rt(request).collab.save_job(body, int(user.id), jid)
    except CollabError as exc:
        return _refuse(str(exc), exc.status)


@admin.delete("/jobs/{jid}", summary="Delete a scheduled job")
async def delete_job(jid: str, request: Request, _: Any = Depends(admin_user)) -> Any:
    _rt(request).collab.delete_job(jid)
    return {"ok": True}


@admin.post("/jobs/{jid}/run", summary="Run a scheduled job now")
async def run_job(jid: str, request: Request, _: Any = Depends(admin_user)) -> Any:
    try:
        _rt(request).collab.kick(jid)
    except CollabError as exc:
        return _refuse(str(exc), exc.status)
    return {"started": True}


@admin.get("/jobs/{jid}/runs", summary="Recent runs of a job, with their answers")
async def job_runs(jid: str, request: Request, _: Any = Depends(admin_user)) -> Any:
    return {"items": _rt(request).collab.job_runs(jid)}


# ── admin: document sources ──────────────────────────────────────────────────


@admin.get("/doc-sources", summary="Document sources and the knowledge bases they fill")
async def doc_sources(request: Request, _: Any = Depends(admin_user)) -> Any:
    rt = _rt(request)
    return {
        "items": rt.docsources.sources(),
        "bases": [
            {"id": b.id, "name": b.name} for b in rt.server.services.knowledge_repo.list_all()
        ],
    }


@admin.post("/doc-sources", summary="Add a document source")
async def add_doc_source(body: SourceBody, request: Request, _: Any = Depends(admin_user)) -> Any:
    try:
        return _rt(request).docsources.save(body)
    except SourceError as exc:
        return _refuse(str(exc))


@admin.put("/doc-sources/{sid}", summary="Change a document source")
async def put_doc_source(
    sid: str, body: SourceBody, request: Request, _: Any = Depends(admin_user)
) -> Any:
    try:
        return _rt(request).docsources.save(body, sid)
    except SourceError as exc:
        return _refuse(str(exc))


class DeleteSourceBody(BaseModel):
    remove_documents: bool = False


@admin.post(
    "/doc-sources/{sid}/delete", summary="Delete a document source, optionally its documents"
)
async def delete_doc_source(
    sid: str, body: DeleteSourceBody, request: Request, _: Any = Depends(admin_user)
) -> Any:
    try:
        return {
            "removed": _rt(request).docsources.delete(sid, remove_documents=body.remove_documents)
        }
    except SourceError as exc:
        return _refuse(str(exc), 404)


@admin.post("/doc-sources/{sid}/sync", summary="Sync a document source now")
async def sync_doc_source(sid: str, request: Request, _: Any = Depends(admin_user)) -> Any:
    try:
        _rt(request).docsources.kick(sid)
    except SourceError as exc:
        return _refuse(str(exc), 409)
    return {"started": True}
