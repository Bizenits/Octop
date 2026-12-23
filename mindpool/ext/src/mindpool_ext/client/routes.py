"""Work-role HTTP routes (local Octop login) and the lock middleware."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
import uuid
import webbrowser
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from octop.api.deps import current_user, require_admin

from ..settings import load_settings, mindpool_dir, mode_label
from .projects import (
    PROJECT_TOOLS_DISABLED,
    Project,
    ProjectError,
    is_project_expert,
    load_projects,
    mark_onboarded,
    open_native,
    project_alias,
    project_instructions,
    resolve_inside,
    save_projects,
    scan_overview,
    validate_folder,
    workspace_host_path,
)
from .runtime import ClientRuntime

router = APIRouter(prefix="/api/mindpool/client", tags=["mindpool"])


_LOOPBACK = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"})


def _is_loopback(request: Request) -> bool:
    return (request.client.host if request.client else "") in _LOOPBACK


def _rt(request: Request) -> ClientRuntime:
    rt: ClientRuntime = request.app.state.mindpool_client
    return rt


@router.get("/status", summary="Work-mode enrollment and policy status")
async def status(request: Request, _: Any = Depends(current_user)) -> dict[str, Any]:
    return _rt(request).view()


@router.get("/dlp", summary="What the company's content check did to recent calls")
async def dlp_notices(
    request: Request, after: int = 0, _: Any = Depends(current_user)
) -> dict[str, Any]:
    return _rt(request).dlp_notices.after(after)


class EnrollBody(BaseModel):
    sso: bool = Field(
        default=True,
        description="Sign in with the company account in a browser on this computer.",
    )
    open_browser: bool = Field(
        default=False, description="Open the sign-in page in this computer's default browser."
    )


@router.post("/enroll", summary="Start enrolling this computer with the company server")
async def enroll(
    request: Request, body: EnrollBody | None = None, _: Any = Depends(require_admin())
) -> dict[str, Any]:
    body = body or EnrollBody()
    rt = _rt(request)
    view = await rt.begin_enrollment(sso=body.sso)
    url = (view.get("pending") or {}).get("verification_url", "")
    if body.open_browser and url and _is_loopback(request):
        # The work instance runs on the employee's own computer (desktop app or
        # `mindpool work`), so its default browser is the right one.
        await asyncio.get_running_loop().run_in_executor(None, webbrowser.open, url)
    return view


_DONE_PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>Mindpool</title><style>body{{font:16px/1.6 -apple-system,"PingFang SC",
"Microsoft YaHei",sans-serif;display:flex;align-items:center;justify-content:center;
min-height:90vh;margin:0;color:#1f2329}}div{{max-width:420px;text-align:center}}
h1{{font-size:22px}}p{{color:#646a73}}</style></head><body><div><h1>{title}</h1>
<p>{body}</p></div></body></html>"""


@router.get("/sso/callback", summary="Browser lands here after approving this computer")
async def sso_callback(request: Request, code: str = "", confirm: str = "") -> Any:
    from fastapi.responses import HTMLResponse

    if not _is_loopback(request):
        return HTMLResponse(status_code=403, content="forbidden")
    ok = await _rt(request).confirm_sso(code[:20], confirm[:200])
    if ok:
        page = _DONE_PAGE.format(
            title="已登录公司账号",
            body=f"这台电脑的{mode_label()}已连接公司。可以关掉这个页面，回到 Mindpool。",
        )
        return HTMLResponse(page)
    page = _DONE_PAGE.format(
        title="没能完成登录",
        body="这次登录已失效或不是从这台电脑发起的。回到 Mindpool，再点一次“用公司账号登录”。",
    )
    return HTMLResponse(page, status_code=400)


@router.post("/catalog/sync", summary="Fetch the company catalog now")
async def catalog_sync(request: Request, _: Any = Depends(current_user)) -> Any:
    rt = _rt(request)
    if not rt.state.device_token:
        return JSONResponse(status_code=409, content={"message": "这台电脑还没有完成入网"})
    await rt.sync_catalog()
    return rt.view()


@router.post("/catalog/{kind}/{ref_id}/install", summary="Install an optional catalog item")
async def catalog_install(
    kind: str, ref_id: str, request: Request, _: Any = Depends(current_user)
) -> Any:
    rt = _rt(request)
    if not any(i.get("kind") == kind and i.get("ref_id") == ref_id for i in rt.state.catalog):
        return JSONResponse(status_code=404, content={"message": "公司目录里没有这一项"})
    try:
        await rt.install_item(kind, ref_id)
    except Exception as exc:
        return JSONResponse(status_code=502, content={"message": f"安装失败：{exc}"})
    return rt.view()


@router.get("/skills/local", summary="Skill packages on this computer that can be shared")
async def local_skills(request: Request, _: Any = Depends(current_user)) -> Any:
    rt = _rt(request)
    from_company = {
        str(v.get("local_id")) for v in rt.state.catalog_installed.values() if v.get("local_id")
    }
    rows = [
        r for r in rt.server.services.skill_package_repo.list_all() if str(r.id) not in from_company
    ]
    shared: list[dict[str, Any]] = []
    if rt.mode == "work" and rt.state.device_token:
        with contextlib.suppress(RuntimeError, httpx.HTTPError, ValueError):
            got = await rt.server_json(
                "GET", "/api/mindpool/device/skills/submissions", timeout=5.0
            )
            shared = list((got or {}).get("items") or [])
    return {
        "can_share": rt.mode == "work" and bool(rt.state.device_token),
        "packages": [{"id": str(r.id), "name": r.name, "description": r.description} for r in rows],
        "shared": shared,
    }


class ShareBody(BaseModel):
    note: str = Field(default="", max_length=2000)


@router.post("/skills/{package_id}/share", summary="Share a skill package with the company")
async def share_skill(
    package_id: str, body: ShareBody, request: Request, _: Any = Depends(current_user)
) -> Any:
    from .. import catalog as company_catalog

    rt = _rt(request)
    if rt.mode != "work":
        return JSONResponse(
            status_code=409, content={"message": "只有工作模式可以把技能分享给公司"}
        )
    try:
        meta, files = await asyncio.to_thread(company_catalog.package_files, rt.server, package_id)
        bundle = company_catalog.encode_bundle("skill_package", package_id, meta, files)
    except LookupError:
        return JSONResponse(status_code=404, content={"message": "找不到这个技能包"})
    except ValueError as exc:
        return JSONResponse(status_code=413, content={"message": str(exc)})
    try:
        return await rt.server_json(
            "POST", "/api/mindpool/device/skills/submit", {"bundle": bundle, "note": body.note}
        )
    except (RuntimeError, httpx.HTTPError) as exc:
        return JSONResponse(status_code=502, content={"message": f"没能分享：{exc}"})


class ConsentBody(BaseModel):
    version: int = Field(ge=1)


@router.post("/consent", summary="Confirm the company's work-record notice")
async def consent(body: ConsentBody, request: Request, _: Any = Depends(current_user)) -> Any:
    rt = _rt(request)
    if body.version != rt.state.notice_version:
        return JSONResponse(status_code=409, content={"message": "说明已更新，请刷新页面后再确认"})
    try:
        await rt.confirm_notice(body.version)
    except (RuntimeError, httpx.HTTPError) as exc:
        return JSONResponse(status_code=502, content={"message": f"没能确认：{exc}"})
    return rt.view()


@router.post("/sync", summary="Fetch the work policy now")
async def sync(request: Request, _: Any = Depends(current_user)) -> dict[str, Any]:
    rt = _rt(request)
    if rt.state.device_token and not rt.state.locked:
        await rt.sync_bundle()
        await rt.push_usage()
    return rt.view()


class LiveBody(BaseModel):
    enabled: bool = Field(description="Show this computer's running conversations on the web.")


@router.put("/live", summary="Turn the live view on the company web page on or off")
async def set_live(body: LiveBody, request: Request, _: Any = Depends(current_user)) -> Any:
    rt = _rt(request)
    if body.enabled and not rt.live.allowed():
        return JSONResponse(
            status_code=409,
            content={"message": "公司没有开放实时查看，或这台电脑还没连上公司"},
        )
    rt.live.set_enabled(body.enabled)
    return rt.view()


class ServerBody(BaseModel):
    server_url: str = Field(min_length=8, max_length=300, description="https://ai.example.com")


@router.put("/server", summary="Set the company server address")
async def set_server(
    body: ServerBody, request: Request, _: Any = Depends(require_admin())
) -> dict[str, Any]:
    url = body.server_url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        return JSONResponse(  # type: ignore[return-value]
            status_code=400, content={"message": "地址需要以 http:// 或 https:// 开头"}
        )
    if os.environ.get("MINDPOOL_SERVER_URL"):
        return JSONResponse(  # type: ignore[return-value]
            status_code=409,
            content={"message": "地址由环境变量 MINDPOOL_SERVER_URL 指定，这里改不了"},
        )
    path = mindpool_dir() / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8")) or {}
        except ValueError:
            data = {}
    data.update({"role": load_settings().role or "work", "server_url": url})
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    rt = _rt(request)
    rt.state.pending = {}
    rt.state.status = "not_enrolled"
    return rt.view()


# Paths a locked work instance still serves, so the dashboard can load and
# explain why it is locked.
_LOCKED_ALLOW = (
    "/api/mindpool/",
    "/api/auth/",
    "/api/health",
    "/api/i18n",
    "/api/setup",
    "/api/settings/timezone",
    "/api/app-config",
    "/api/themes",
    "/api/users/me",
    "/api/filesystem",
)
_MODEL_SETTINGS = ("/api/admin/providers", "/api/providers", "/api/admin/security")
_PROVIDER_WRITE_ALLOW = ("/api/providers/active-model",)


def install_lock_middleware(app: Any, rt: ClientRuntime) -> None:
    @app.middleware("http")  # type: ignore[untyped-decorator]
    async def _mindpool_lock(
        request: Request, call_next: Callable[[Request], Awaitable[Any]]
    ) -> Any:
        path = request.url.path
        if path.startswith("/api/"):
            work_role = load_settings().role == "work"
            # A locked work instance stops; personal mode only loses the company
            # connection and stays usable on its own.
            if rt.state.locked and work_role and not path.startswith(_LOCKED_ALLOW):
                return JSONResponse(
                    status_code=423,
                    content={
                        "code": "MINDPOOL_LOCKED",
                        "message": rt.state.last_error or "工作模式已锁定",
                    },
                )
            write = request.method not in ("GET", "HEAD", "OPTIONS")
            if write and path.endswith("/computer-use") and is_project_expert(path.split("/")[3]):
                return JSONResponse(
                    status_code=403,
                    content={
                        "code": "MINDPOOL_MANAGED",
                        "message": "文件夹项目的 AI 只在文件夹里读写，不能打开电脑操控",
                    },
                )
            if write and (reason := rt.rules.refuse(path)):
                return JSONResponse(
                    status_code=403, content={"code": "MINDPOOL_MANAGED", "message": reason}
                )
            if (
                write
                and path.startswith(_MODEL_SETTINGS)
                and not path.startswith(_PROVIDER_WRITE_ALLOW)
                and rt.state.device_token
                and rt.state.bundle.get("lock_model_settings", True)
            ):
                return JSONResponse(
                    status_code=403,
                    content={
                        "code": "MINDPOOL_MANAGED",
                        "message": f"{mode_label()}的模型由公司统一管理，不能在这里修改",
                    },
                )
        return await call_next(request)


# ── Folder projects ──────────────────────────────────────────────────────────

projects_router = APIRouter(prefix="/api/mindpool/projects", tags=["mindpool"])


def _project_error(exc: ProjectError, status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": exc.code, "message": exc.message})


def _find(project_id: str) -> Project | None:
    return next((p for p in load_projects() if p.project_id == project_id), None)


def _overview_path(project_id: str) -> Any:
    return mindpool_dir() / "overviews" / f"{project_id}.json"


def _save_overview(project_id: str, ov: dict[str, Any]) -> None:
    path = _overview_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ov, ensure_ascii=False), encoding="utf-8")


def _load_overview(project_id: str) -> dict[str, Any] | None:
    path = _overview_path(project_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _project_view(request: Request, p: Project) -> dict[str, Any]:
    server = _rt(request).server
    row = server.app_runtime.agent_registry.get_row(p.agent_id) if server.app_runtime else None
    return {
        **p.public(),
        "folder_exists": Path(p.path).is_dir(),
        "agent_state": str(getattr(row, "state", "") or "missing") if row else "missing",
    }


@projects_router.get("", summary="Folder projects on this computer")
async def list_projects(request: Request, _: Any = Depends(current_user)) -> list[dict[str, Any]]:
    return [_project_view(request, p) for p in load_projects()]


class ProjectCreateBody(BaseModel):
    path: str = Field(min_length=1, max_length=1000, description="Absolute folder path.")
    name: str | None = Field(default=None, max_length=80)


@projects_router.post("", summary="Make a folder a project")
async def create_project(
    body: ProjectCreateBody, request: Request, user: Any = Depends(current_user)
) -> Any:
    from octop.infra.agents.manager import AgentCreateSpec

    rt = _rt(request)
    projects = load_projects()
    try:
        folder, existing = validate_folder(body.path, projects)
    except ProjectError as exc:
        return _project_error(exc)
    if existing is not None:
        return {**_project_view(request, existing), "duplicate": True}
    name = (body.name or folder.name).strip()[:80] or folder.name
    ov = scan_overview(folder)
    registry = rt.server.app_runtime.agent_registry
    taken = {str(getattr(r, "name", "")) for r in registry.list_rows() if r.user_id == user.id}
    agent_name = name
    n = 2
    while agent_name in taken:
        agent_name = f"{name} ({n})"
        n += 1
    spec = AgentCreateSpec(
        name=agent_name,
        user_id=user.id,
        description=f"项目文件夹：{folder.name}",
        system_prompt=project_instructions(name, ov),
        config={
            "backend": {"type": "filesystem", "root_dir": str(folder), "virtual_mode": True},
            "tools_disabled": list(PROJECT_TOOLS_DISABLED),
        },
        icon_name="folder",
    )

    async def _onboard(new_row: Any, _workspace: Any) -> None:
        # Runs before the expert first starts, so harness sees the marker on
        # its first graph build (instructions and approvals depend on it).
        mark_onboarded(registry.get_config(new_row.agent_id))

    row = await registry.create(spec, workspace_initializer=_onboard)
    project = Project(
        project_id=uuid.uuid4().hex[:12],
        name=name,
        path=str(folder),
        agent_id=row.agent_id,
        alias=project_alias(str(folder)),
        created_at=int(time.time()),
    )
    save_projects([*projects, project])
    _save_overview(project.project_id, ov)
    return {**_project_view(request, project), "overview": ov, "duplicate": False}


@projects_router.get("/{project_id}", summary="One project with its opening overview")
async def get_project(
    project_id: str, request: Request, refresh: bool = False, _: Any = Depends(current_user)
) -> Any:
    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    ov = None if refresh else _load_overview(project_id)
    if ov is None and Path(p.path).is_dir():
        ov = scan_overview(Path(p.path))
        _save_overview(project_id, ov)
        registry = _rt(request).server.app_runtime.agent_registry
        with contextlib.suppress(Exception):
            await registry.update(p.agent_id, system_prompt=project_instructions(p.name, ov))
    return {**_project_view(request, p), "overview": ov}


class ProjectModelBody(BaseModel):
    model: str = Field(default="", max_length=200, description="Company model id; empty = default.")


@projects_router.put("/{project_id}/model", summary="Use one of the company's models in a project")
async def set_project_model(
    project_id: str, body: ProjectModelBody, request: Request, _: Any = Depends(current_user)
) -> Any:
    from .runtime import GATEWAY_PROVIDER

    rt = _rt(request)
    projects = load_projects()
    p = next((x for x in projects if x.project_id == project_id), None)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    offered = [m.get("id") for m in (rt.state.bundle.get("gateway") or {}).get("models") or []]
    if body.model and body.model not in offered:
        return JSONResponse(status_code=400, content={"message": "公司没有开放这个模型"})
    registry = rt.server.app_runtime.agent_registry
    await registry.update(
        p.agent_id, default_model=f"{GATEWAY_PROVIDER}/{body.model}" if body.model else None
    )
    p.model = body.model
    save_projects(projects)
    return {**_project_view(request, p), "models": offered}


@projects_router.delete("/{project_id}", summary="Remove a project (the folder is kept)")
async def delete_project(
    project_id: str, request: Request, _: Any = Depends(current_user)
) -> dict[str, bool]:
    projects = load_projects()
    p = next((x for x in projects if x.project_id == project_id), None)
    if p is None:
        return {"removed": False}
    registry = _rt(request).server.app_runtime.agent_registry
    if registry.get_row(p.agent_id) is not None:
        await registry.delete(p.agent_id)
    save_projects([x for x in projects if x.project_id != project_id])
    _overview_path(project_id).unlink(missing_ok=True)
    return {"removed": True}


def checkpoint_root(p: Project, registry: Any) -> Path | None:
    try:
        cfg = registry.get_config(p.agent_id)
    except Exception:
        return None
    ws = workspace_host_path(cfg) if isinstance(cfg, dict) else None
    if ws is None:
        return None
    return ws / str(cfg.get("system_files_path") or ".octop") / "file_checkpoints"


def _read_turns(p: Project, registry: Any) -> list[dict[str, Any]]:
    """Every checkpointed turn of a project, newest first, from upstream checkpoint files."""
    root = checkpoint_root(p, registry)
    turns: list[dict[str, Any]] = []
    if root is None or not root.is_dir():
        return turns
    for tdir in root.iterdir():
        if not tdir.is_dir():
            continue
        for f in tdir.glob("*.json"):
            try:
                at = int(f.stat().st_mtime)
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            changes = data.get("changes") if isinstance(data, dict) else None
            files = []
            for c in changes if isinstance(changes, list) else []:
                if not isinstance(c, dict):
                    continue
                before, after = c.get("before"), c.get("after")
                op = "added" if before is None else ("deleted" if after is None else "modified")
                files.append({"path": str(c.get("path") or ""), "op": op})
            turns.append(
                {
                    "thread_id": tdir.name,
                    "message_id": f.stem,
                    "at": at,
                    "reverted": bool(data.get("reverted")) if isinstance(data, dict) else False,
                    "files": files,
                }
            )
    turns.sort(key=lambda t: t["at"], reverse=True)
    return turns


def _rel(p: Project, host_path: str) -> str:
    root = Path(p.path)
    try:
        return Path(host_path).relative_to(root).as_posix()
    except ValueError:
        return host_path.lstrip("/")


@projects_router.get("/{project_id}/turns", summary="Turns that changed files, newest first")
async def project_turns(
    project_id: str, request: Request, limit: int = 50, _: Any = Depends(current_user)
) -> Any:
    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    registry = _rt(request).server.app_runtime.agent_registry
    turns = _read_turns(p, registry)[: max(1, min(limit, 200))]
    threads = _rt(request).server.services.thread_repo
    titles: dict[str, str] = {}
    for t in turns:
        tid = t["thread_id"]
        if tid not in titles:
            row = threads.get(tid)
            titles[tid] = str(getattr(row, "title", "") or "") if row else ""
        t["title"] = titles[tid]
        t["agent_id"] = p.agent_id
        for f in t["files"]:
            f["rel"] = _rel(p, f["path"])
    return turns


@projects_router.get("/{project_id}/results", summary="Files the AI created or changed")
async def project_results(project_id: str, request: Request, _: Any = Depends(current_user)) -> Any:
    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    root = Path(p.path).resolve()
    threads = _rt(request).server.services.thread_repo
    seen: dict[str, dict[str, Any]] = {}
    registry = _rt(request).server.app_runtime.agent_registry
    for t in _read_turns(p, registry):
        if t["reverted"]:
            continue
        for f in t["files"]:
            rel = _rel(p, f["path"])
            if f["op"] == "deleted" or rel in seen:
                continue
            target = (root / rel).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                continue
            stat = target.stat()
            row = threads.get(t["thread_id"])
            seen[rel] = {
                "path": rel,
                "name": target.name,
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
                "op": f["op"],
                "thread_id": t["thread_id"],
                "message_id": t["message_id"],
                "thread_title": str(getattr(row, "title", "") or "") if row else "",
            }
    from .project_tools import created_files

    for item in created_files(p):
        rel = str(item["path"])
        target = (root / rel).resolve()
        if rel in seen or not item["exists"] or not target.is_relative_to(root):
            continue
        row = threads.get(str(item.get("thread_id") or "")) if item.get("thread_id") else None
        seen[rel] = {
            "path": rel,
            "name": target.name,
            "size": int(item["size"]),
            "mtime": int(target.stat().st_mtime),
            "op": "office",
            "thread_id": str(item.get("thread_id") or ""),
            "message_id": "",
            "thread_title": str(getattr(row, "title", "") or "") if row else "",
        }
    return list(seen.values())


class OpenBody(BaseModel):
    path: str = Field(min_length=1, max_length=1000, description="Path inside the project.")
    reveal: bool = Field(default=False, description="Show in Finder / Explorer instead of opening.")


@projects_router.post("/{project_id}/open", summary="Open a project file with the system app")
async def open_file(
    project_id: str, body: OpenBody, request: Request, _: Any = Depends(current_user)
) -> Any:
    if not _is_loopback(request):
        return JSONResponse(status_code=403, content={"message": "只能在这台电脑上打开文件"})
    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    try:
        target = resolve_inside(p, body.path)
        open_native(target, reveal=body.reveal)
    except ProjectError as exc:
        return _project_error(exc)
    return {"opened": True}


class RewindBody(BaseModel):
    apply: bool = Field(default=False, description="False: preview only.")
    overwrite: list[str] = Field(
        default_factory=list,
        description="Project paths changed outside Mindpool since the turn that the user "
        "chose to restore anyway.",
    )


@projects_router.post(
    "/{project_id}/turns/{thread_id}/{message_id}/rewind",
    summary="Preview or undo one turn's file changes in a project",
)
async def rewind_turn(
    project_id: str,
    thread_id: str,
    message_id: str,
    body: RewindBody,
    request: Request,
    user: Any = Depends(current_user),
) -> Any:
    """Upstream rewind, with checkpoint paths mapped into the folder's own view.

    Upstream checkpoints store host paths; a folder-rooted expert's workspace
    maps those again under the folder, so upstream's own rewind fails there.
    Mapping each path to its ``/relative`` form first makes reads, writes and
    deletes land on the real files.
    """
    from octop.api.common.workspace import require_agent_workspace
    from octop.infra.agents.file_checkpoints import (
        apply_rewind,
        classify_rewind,
        load_checkpoints,
        mark_turn_reverted,
    )
    from octop.infra.utils.read_content import coerce_read_content

    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    server = _rt(request).server
    registry = server.app_runtime.agent_registry
    cfg = registry.get_config(p.agent_id)
    ws_host = workspace_host_path(cfg)
    if ws_host is None:
        return JSONResponse(status_code=409, content={"message": "找不到这个项目的改动记录"})
    raw = load_checkpoints(ws_host, thread_id, message_id)
    changes = []
    for ch in raw:
        rel = _rel(p, str(ch.get("path") or ""))
        if rel.startswith("/") or rel.startswith(".."):
            continue  # not inside this folder
        changes.append({**ch, "path": "/" + rel})
    workspace = await require_agent_workspace(p.agent_id, user=user, server=server, owner_only=True)
    current: dict[str, str | None] = {}
    for ch in changes:
        path = ch["path"]
        try:
            current[path] = (
                coerce_read_content(workspace.read_text(path)) if workspace.exists(path) else None
            )
        except Exception:
            current[path] = None
    groups = classify_rewind(changes, current)

    def view(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "path": c["path"].lstrip("/"),
                "op": "added"
                if c.get("before") is None
                else ("deleted" if c.get("after") is None else "modified"),
            }
            for c in items
        ]

    forced = {"/" + x.lstrip("/") for x in body.overwrite}
    blocked = [c for c in groups["unsafe"] if c["path"] not in forced]
    result: dict[str, Any] = {
        "safe": view(groups["safe"]),
        "changed_outside": view(groups["unsafe"]),
        "can_apply": not blocked and bool(groups["safe"] or groups["unsafe"]),
        "applied": [],
    }
    if not body.apply:
        return result
    if blocked:
        return JSONResponse(
            status_code=409,
            content={
                **result,
                "message": "有文件在这一轮之后被改过，请逐个确认是否覆盖",
            },
        )
    todo = groups["safe"] + [c for c in groups["unsafe"] if c["path"] in forced]
    applied = apply_rewind(workspace, todo)
    if applied:
        with contextlib.suppress(Exception):
            mark_turn_reverted(ws_host, thread_id, message_id)
    result["applied"] = [x.lstrip("/") for x in applied]
    return result


# ── batch 13: search, Office files, timeline ──────────────────────────────────


@projects_router.get("/{project_id}/search", summary="Full-text search of the project folder")
async def project_search(
    project_id: str, q: str = "", k: int = 20, _: Any = Depends(current_user)
) -> Any:
    from .project_tools import ProjectIndex

    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    if not Path(p.path).is_dir():
        return JSONResponse(status_code=409, content={"message": "项目文件夹不存在"})
    hits = await asyncio.to_thread(ProjectIndex(p).search, q, max(1, min(k, 50)))
    return {"hits": hits}


@projects_router.get("/{project_id}/office", summary="Office files the AI made in this project")
async def project_office(project_id: str, _: Any = Depends(current_user)) -> Any:
    from .project_tools import created_files

    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    return created_files(p)


class OfficeRemoveBody(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


@projects_router.post("/{project_id}/office/remove", summary="Delete an Office file the AI made")
async def project_office_remove(
    project_id: str, body: OfficeRemoveBody, _: Any = Depends(current_user)
) -> Any:
    from .project_tools import OfficeError, remove_created

    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    try:
        return {"removed": remove_created(p, body.path)}
    except OfficeError as exc:
        return JSONResponse(status_code=400, content={"message": str(exc)})


TIMELINE_ROWS = 600


@projects_router.get("/{project_id}/timeline", summary="Recent turns of the project, step by step")
async def project_timeline(
    project_id: str, request: Request, limit: int = 10, _: Any = Depends(current_user)
) -> Any:
    from .records import timeline_turns

    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    db = _rt(request).server.services.db
    with db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT m.id, m.thread_id, m.role, m.message_id, m.created_at, m.message_json "
                "FROM thread_messages m JOIN threads t ON t.thread_id = m.thread_id "
                "WHERE t.agent_id = ? ORDER BY m.id DESC LIMIT ?",
                (p.agent_id, TIMELINE_ROWS),
            ).fetchall()
        ]
    rows.reverse()
    threads = _rt(request).server.services.thread_repo
    turns = timeline_turns(rows)[-max(1, min(limit, 50)) :]
    titles: dict[str, str] = {}
    for t in turns:
        tid = t["thread_id"]
        if tid not in titles:
            row = threads.get(tid)
            titles[tid] = str(getattr(row, "title", "") or "") if row else ""
        t["title"] = titles[tid]
    turns.reverse()
    await _attach_feedback(_rt(request), turns)
    return {
        "agent_id": p.agent_id,
        "turns": turns,
        "feedback": _rt(request).mode == "work" and bool(_rt(request).state.device_token),
    }


async def _attach_feedback(rt: ClientRuntime, turns: list[dict[str, Any]]) -> None:
    """Each turn's rating from the company server, when this is an enrolled work instance."""
    if rt.mode != "work" or not rt.state.device_token or not turns:
        return
    ids = sorted({t["thread_id"] for t in turns})
    try:
        got = await rt.server_json(
            "POST", "/api/mindpool/device/feedback/mine", {"thread_ids": ids}, timeout=5.0
        )
    except (RuntimeError, httpx.HTTPError, ValueError):
        return
    marks = {(i["thread_id"], int(i["turn_at"])): i for i in (got or {}).get("items") or []}
    for t in turns:
        m = marks.get((t["thread_id"], int(t["started_at"])))
        if m:
            t["rating"] = m["rating"]
            t["comment"] = m.get("comment") or ""


class MinuteBody(BaseModel):
    link: str = Field(min_length=1, max_length=500)


MINUTES_DIR = "飞书妙记"


@projects_router.post("/{project_id}/minutes", summary="Bring a Feishu minute's transcript in")
async def project_minutes(
    project_id: str, body: MinuteBody, request: Request, _: Any = Depends(current_user)
) -> Any:
    rt = _rt(request)
    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    if rt.mode != "work" or not rt.state.device_token or rt._http is None:
        return JSONResponse(status_code=409, content={"message": "飞书妙记只能在工作模式里导入"})
    try:
        resp = await rt._http.post(
            f"{rt.server_url}/api/mindpool/device/feishu/minutes",
            json={"link": body.link},
            headers=rt._auth(),
            timeout=60.0,
        )
    except httpx.HTTPError as exc:
        return JSONResponse(status_code=502, content={"message": f"连不上公司服务器：{exc}"})
    try:
        got = resp.json()
    except ValueError:
        got = {}
    if resp.status_code >= 400:
        message = str(got.get("message") or f"公司服务器返回 HTTP {resp.status_code}")
        if got.get("code") == "feishu_not_connected":
            # Not an error of this page: the employee connects once on the company
            # server's own page, signed in there, and comes back.
            return {
                "connected": False,
                "message": message,
                "connect_url": f"{rt.server_url}{got.get('page') or '/mindpool/feishu'}",
            }
        return JSONResponse(status_code=resp.status_code, content={"message": message})
    title = safe_minute_title(str(got.get("title") or ""))
    folder = Path(p.path) / MINUTES_DIR
    target = folder / f"{title}.md"
    n = 2
    while target.exists():
        target = folder / f"{title} ({n}).md"
        n += 1
    head = f"# {got.get('title') or title}\n\n"
    if got.get("url"):
        head += f"来源：{got['url']}\n\n"
    folder.mkdir(parents=True, exist_ok=True)
    target.write_text(head + str(got.get("text") or ""), encoding="utf-8")
    return {
        "connected": True,
        "path": str(target.relative_to(Path(p.path))),
        "title": got.get("title") or title,
    }


def safe_minute_title(title: str) -> str:
    """A file name from a minute's title, without folders or characters Windows refuses."""
    import re

    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title).strip().strip(".")
    return re.sub(r"\s+", " ", cleaned)[:80] or "飞书妙记"


ARCHIVE_FILE_BYTES = 20 * 1024 * 1024
ARCHIVE_TOTAL_BYTES = 60 * 1024 * 1024


class ArchiveBody(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=50)
    title: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    team: bool = False


@projects_router.post("/{project_id}/archive", summary="Archive result files on the company server")
async def project_archive(
    project_id: str, body: ArchiveBody, request: Request, _: Any = Depends(current_user)
) -> Any:
    import base64

    rt = _rt(request)
    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    if rt.mode != "work":
        return JSONResponse(
            status_code=409, content={"message": "只有工作模式的成果可以归档到公司"}
        )
    files, total = [], 0
    root = Path(p.path).resolve()
    for rel in dict.fromkeys(body.paths):
        try:
            target = resolve_inside(p, rel)
        except ProjectError as exc:
            return JSONResponse(status_code=400, content={"message": f"{rel}：{exc.message}"})
        if not target.is_file():
            return JSONResponse(status_code=400, content={"message": f"{rel} 不是文件"})
        size = target.stat().st_size
        total += size
        if size > ARCHIVE_FILE_BYTES or total > ARCHIVE_TOTAL_BYTES:
            return JSONResponse(
                status_code=413, content={"message": "单个文件不超过 20 MB，一次不超过 60 MB"}
            )
        data = await asyncio.to_thread(target.read_bytes)
        files.append(
            {
                "path": target.relative_to(root).as_posix(),
                "data": base64.b64encode(data).decode("ascii"),
            }
        )
    try:
        return await rt.server_json(
            "POST",
            "/api/mindpool/device/archives",
            {
                "title": body.title,
                "note": body.note,
                "team": body.team,
                "project_name": p.name,
                "files": files,
            },
            timeout=120.0,
        )
    except (RuntimeError, httpx.HTTPError) as exc:
        return JSONResponse(status_code=502, content={"message": f"没能归档：{exc}"})


class FeedbackBody(BaseModel):
    thread_id: str = Field(min_length=1, max_length=200)
    turn_at: int = Field(ge=0)
    rating: str = Field(pattern="^(up|down|none)$")
    comment: str = Field(default="", max_length=2000)


@projects_router.post("/{project_id}/feedback", summary="Rate an answer for the company")
async def project_feedback(
    project_id: str, body: FeedbackBody, request: Request, _: Any = Depends(current_user)
) -> Any:
    from .records import timeline_turns

    rt = _rt(request)
    p = _find(project_id)
    if p is None:
        return JSONResponse(status_code=404, content={"message": "项目不存在"})
    if rt.mode != "work":
        return JSONResponse(
            status_code=409, content={"message": "只有工作模式的回答可以评价给公司"}
        )
    db = rt.server.services.db
    with db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT m.id, m.thread_id, m.role, m.message_id, m.created_at, m.message_json "
                "FROM thread_messages m JOIN threads t ON t.thread_id = m.thread_id "
                "WHERE t.agent_id = ? AND m.thread_id = ? ORDER BY m.id",
                (p.agent_id, body.thread_id),
            ).fetchall()
        ]
    turn = next((t for t in timeline_turns(rows) if t["started_at"] == body.turn_at), None)
    if turn is None:
        return JSONResponse(status_code=404, content={"message": "找不到这一轮对话"})
    try:
        return await rt.server_json(
            "POST",
            "/api/mindpool/device/feedback",
            {
                **body.model_dump(),
                "question": turn["question"],
                "answer": turn["answer"],
                "project_name": p.name,
            },
        )
    except (RuntimeError, httpx.HTTPError) as exc:
        return JSONResponse(status_code=502, content={"message": f"没能提交评价：{exc}"})
