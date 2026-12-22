"""Desktop client releases the company publishes itself.

The admin creates a release (version, notes, whether it is required) and adds
one installer per platform, either uploaded to this server or as an https
address with its SHA-256. Desktop clients read ``GET /api/mindpool/desktop/
downloads`` in the shape the upstream shell already understands, so they
update from the company server instead of from Octop.

Uploaded installers live in ``$OCTOP_HOME/mindpool/releases/<version>/``.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator

from octop.api.deps import require_admin

from ..settings import mindpool_dir
from .changes import note_changes
from .runtime import ServerRuntime
from .store import now

# Upstream shell keys, plus Linux (the Mindpool shell adds it).
PLATFORMS = ("mac_arm", "mac_intel", "win_x64", "win_arm", "linux_x64")
INSTALLER_EXT = {"dmg", "pkg", "exe", "msi", "appimage", "deb"}
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+([.-]?[A-Za-z0-9]+)*$")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")

public = APIRouter(prefix="/api/mindpool/desktop", tags=["mindpool"])
admin = APIRouter(prefix="/api/mindpool/admin/releases", tags=["mindpool"])

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_releases (
        version    TEXT PRIMARY KEY,
        notes      TEXT NOT NULL DEFAULT '',
        required   INTEGER NOT NULL DEFAULT 0,
        published  INTEGER NOT NULL DEFAULT 0,
        assets     TEXT NOT NULL DEFAULT '{}',
        created_at BIGINT NOT NULL,
        created_by BIGINT NOT NULL
    )""",
)


def _key(v: str) -> tuple[int, int, int, int, str]:
    """Order like the shell does: a release beats its own pre-releases."""
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(.*)$", v.strip())
    if not m:
        return (0, 0, 0, 0, "")
    pre = m.group(4).lstrip("-._")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, pre)


def releases_dir() -> Path:
    return mindpool_dir() / "releases"


class ReleaseStore:
    def __init__(self, db: Any) -> None:
        self._db = db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def all(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM mindpool_releases").fetchall()]
        for r in rows:
            r["assets"] = json.loads(r.get("assets") or "{}")
            r["required"] = bool(r["required"])
            r["published"] = bool(r["published"])
        rows.sort(key=lambda r: _key(r["version"]), reverse=True)
        return rows

    def get(self, version: str) -> dict[str, Any] | None:
        return next((r for r in self.all() if r["version"] == version), None)

    def create(self, version: str, notes: str, required: bool, user_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_releases(version, notes, required, published, assets, "
                "created_at, created_by) VALUES (?, ?, ?, 0, '{}', ?, ?)",
                (version, notes, int(required), now(), user_id),
            )

    def update(self, version: str, **fields: Any) -> None:
        sets, params = [], []
        for k, v in fields.items():
            sets.append(f"{k} = ?")
            params.append(json.dumps(v) if k == "assets" else int(v) if isinstance(v, bool) else v)
        params.append(version)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE mindpool_releases SET {', '.join(sets)} WHERE version = ?", params
            )

    def delete(self, version: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_releases WHERE version = ?", (version,))


def _store(request: Request) -> ReleaseStore:
    rt = ServerRuntime.of(request)
    return rt.releases


def manifest(rows: list[dict[str, Any]], base_url: str) -> dict[str, Any]:
    """The newest published release in the upstream ``/api/downloads`` shape."""
    published = [r for r in rows if r["published"] and r["assets"]]
    min_version = ""
    for r in published:
        if r["required"] and (not min_version or _key(r["version"]) > _key(min_version)):
            min_version = r["version"]
    client: dict[str, Any] = {}
    if published:
        top = published[0]
        assets = {}
        for plat, a in top["assets"].items():
            url = (
                a.get("url")
                or f"{base_url}/api/mindpool/desktop/files/{top['version']}/{a['name']}"
            )
            assets[plat] = {
                "name": a["name"],
                "ext": a["ext"],
                "url": url,
                "sha256": a.get("sha256", ""),
                "size": a.get("size", 0),
            }
        client["stable"] = {
            "tag": top["version"],
            "releasesUrl": f"{base_url}/mindpool/releases",
            "notes": top["notes"],
            "assets": assets,
        }
    return {"success": True, "data": {"client": client, "min_version": min_version}}


def _base_url(request: Request) -> str:
    return str(request.base_url).rstrip("/")


@public.get("/downloads", summary="Newest desktop client release (upstream manifest shape)")
async def downloads(request: Request) -> dict[str, Any]:
    return manifest(_store(request).all(), _base_url(request))


@public.get("/files/{version}/{name}", summary="Download an installer uploaded to this server")
async def download_file(version: str, name: str, request: Request) -> Any:
    rel = _store(request).get(version)
    if rel is None or not rel["published"]:
        return JSONResponse(status_code=404, content={"message": "not found"})
    if not any(a.get("name") == name and not a.get("url") for a in rel["assets"].values()):
        return JSONResponse(status_code=404, content={"message": "not found"})
    path = releases_dir() / version / name
    if not path.is_file():
        return JSONResponse(status_code=404, content={"message": "not found"})
    return FileResponse(path, filename=name, media_type="application/octet-stream")


# ── Admin ────────────────────────────────────────────────────────────────────


class ReleaseBody(BaseModel):
    version: str = Field(min_length=5, max_length=40)
    notes: str = Field(default="", max_length=4000)
    required: bool = Field(default=False, description="Clients below this version must upgrade.")

    @field_validator("version")
    @classmethod
    def _version(cls, v: str) -> str:
        v = v.strip().lstrip("v")
        if not VERSION_RE.match(v):
            raise ValueError("version must look like 0.3.0 or 0.3.0b1")
        return v


class ReleasePatch(BaseModel):
    notes: str | None = Field(default=None, max_length=4000)
    required: bool | None = None
    published: bool | None = None


class AssetLink(BaseModel):
    url: str = Field(max_length=1000)
    sha256: str = Field(min_length=64, max_length=64)
    name: str = Field(default="", max_length=200)

    @field_validator("url")
    @classmethod
    def _https(cls, v: str) -> str:
        u = urlsplit(v.strip())
        if u.scheme != "https" or not u.hostname:
            raise ValueError("installer address must be https")
        return v.strip()

    @field_validator("sha256")
    @classmethod
    def _hex(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", v):
            raise ValueError("sha256 must be 64 hex characters")
        return v


def _need(store: ReleaseStore, version: str) -> dict[str, Any]:
    rel = store.get(version)
    if rel is None:
        raise HTTPException(404, "release not found")
    return rel


def _ext(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in INSTALLER_EXT:
        raise HTTPException(
            422,
            f"installer type .{ext or '?'} is not supported (dmg, pkg, exe, msi, AppImage, deb)",
        )
    return ext


def _platform(p: str) -> str:
    if p not in PLATFORMS:
        raise HTTPException(422, f"platform must be one of {PLATFORMS}")
    return p


@admin.get("", summary="Desktop client releases")
async def list_releases(request: Request, _: Any = Depends(require_admin())) -> dict[str, Any]:
    rows = _store(request).all()
    m = manifest(rows, _base_url(request))
    return {
        "releases": rows,
        "latest": m["data"]["client"].get("stable"),
        "min_version": m["data"]["min_version"],
    }


@admin.post("", summary="Create a release (unpublished until it has installers and is published)")
async def create_release(
    body: ReleaseBody, request: Request, user: Any = Depends(require_admin())
) -> dict[str, Any]:
    store = _store(request)
    if store.get(body.version) is not None:
        raise HTTPException(409, "this version already exists")
    store.create(body.version, body.notes, body.required, int(user.id))
    return _need(store, body.version)


@admin.patch("/{version}", summary="Change notes, required flag or publish state")
async def patch_release(
    version: str, body: ReleasePatch, request: Request, _: Any = Depends(require_admin())
) -> dict[str, Any]:
    store = _store(request)
    rel = _need(store, version)
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if fields.get("published") and not rel["assets"]:
        raise HTTPException(422, "add at least one installer first")
    if fields:
        store.update(version, **fields)
        note_changes({k: rel.get(k) for k in fields}, fields)
    return _need(store, version)


@admin.delete("/{version}", summary="Delete a release and its uploaded installers")
async def delete_release(
    version: str, request: Request, _: Any = Depends(require_admin())
) -> dict[str, bool]:
    store = _store(request)
    _need(store, version)
    store.delete(version)
    shutil.rmtree(releases_dir() / version, ignore_errors=True)
    return {"deleted": True}


@admin.post("/{version}/assets/{platform}/upload", summary="Upload the installer for one platform")
async def upload_asset(
    version: str,
    platform: str,
    request: Request,
    file: UploadFile = File(...),
    _: Any = Depends(require_admin()),
) -> dict[str, Any]:
    store = _store(request)
    rel = _need(store, version)
    _platform(platform)
    raw_name = (file.filename or "").split("/")[-1].split("\\")[-1]
    ext = _ext(raw_name)
    name = _SAFE_NAME.sub("-", raw_name).strip("-.") or f"Mindpool-{version}.{ext}"
    folder = releases_dir() / version
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{name}.part"
    digest = hashlib.sha256()
    size = 0
    with tmp.open("wb") as fh:
        while chunk := await file.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
            fh.write(chunk)
    tmp.replace(folder / name)
    assets = dict(rel["assets"])
    old = assets.get(platform)
    if old and not old.get("url") and old.get("name") != name:
        (folder / old["name"]).unlink(missing_ok=True)
    assets[platform] = {"name": name, "ext": ext, "sha256": digest.hexdigest(), "size": size}
    store.update(version, assets=assets)
    return _need(store, version)


@admin.put("/{version}/assets/{platform}/link", summary="Point one platform at an https installer")
async def link_asset(
    version: str,
    platform: str,
    body: AssetLink,
    request: Request,
    _: Any = Depends(require_admin()),
) -> dict[str, Any]:
    store = _store(request)
    rel = _need(store, version)
    _platform(platform)
    name = body.name or urlsplit(body.url).path.rsplit("/", 1)[-1]
    ext = _ext(name)
    assets = dict(rel["assets"])
    assets[platform] = {
        "name": _SAFE_NAME.sub("-", name),
        "ext": ext,
        "url": body.url,
        "sha256": body.sha256,
    }
    store.update(version, assets=assets)
    return _need(store, version)


@admin.delete("/{version}/assets/{platform}", summary="Remove one platform's installer")
async def remove_asset(
    version: str, platform: str, request: Request, _: Any = Depends(require_admin())
) -> dict[str, Any]:
    store = _store(request)
    rel = _need(store, version)
    assets = dict(rel["assets"])
    old = assets.pop(platform, None)
    if old and not old.get("url"):
        (releases_dir() / version / old["name"]).unlink(missing_ok=True)
    store.update(version, assets=assets, **({"published": False} if not assets else {}))
    return _need(store, version)
