"""Company catalog of skill packages and experts, shared by server and work instance.

The admin picks skill packages and published experts that already exist on the
company server (made in-house, or installed there from SkillHub / the Octop
market) and publishes them to work instances, each marked required or optional.
A bundle is the item's files plus a content hash; a work instance installs
required items by itself and optional ones when the employee asks, and updates
whatever it installed when the hash changes.
"""

from __future__ import annotations

import base64
import hashlib
import shutil
import tempfile
from pathlib import Path
from typing import Any, Literal

Kind = Literal["skill_package", "expert"]
KINDS: tuple[Kind, ...] = ("skill_package", "expert")
MAX_BUNDLE_BYTES = 32 * 1024 * 1024


def skill_store(server: Any) -> Any:
    from octop.infra.skills.skill_package_store import SkillPackageStore

    return SkillPackageStore(
        repo=server.services.skill_package_repo,
        root=server.paths.skill_packages_dir,
        database=server.services.config.database,
    )


def content_hash(files: list[tuple[str, bytes]], meta: dict[str, Any]) -> str:
    h = hashlib.sha256()
    for key in ("name", "description"):
        h.update(str(meta.get(key, "")).encode("utf-8") + b"\0")
    for path, data in sorted(files):
        h.update(path.encode("utf-8") + b"\0")
        h.update(hashlib.sha256(data).digest())
    return h.hexdigest()


# ── Reading on the company server ────────────────────────────────────────────


def package_files(server: Any, package_id: str) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    """``skills/<slug>/<path>`` files of a server skill package."""
    store = skill_store(server)
    row = server.services.skill_package_repo.get(package_id)
    if row is None:
        raise LookupError(package_id)
    files: list[tuple[str, bytes]] = []
    for summary in store.list_skill_summaries(package_id):
        if summary.get("corrupt"):
            continue
        slug = str(summary.get("slug") or "")
        for rel, data in store.read_skill_files(package_id, slug):
            files.append((f"{slug}/{rel}", data))
    meta = {"name": row.name, "description": row.description, "icon_name": row.icon_name}
    return meta, files


def expert_files(server: Any, expert_id: str) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    """Snapshot files of a server published expert."""
    from octop.infra.db.repos.control_files import ControlFileRepo

    row = server.services.published_expert_repo.get(expert_id)
    if row is None:
        raise LookupError(expert_id)
    files = list(
        server.services.control_file_repo.list_files(ControlFileRepo.PUBLISHED_EXPERT, expert_id)
    )
    meta = {
        "name": row.name,
        "description": row.description,
        "slug": row.slug,
        "icon_name": row.icon_name,
        "color": row.color,
    }
    return meta, files


def read_item(
    server: Any, kind: str, ref_id: str
) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    if kind == "skill_package":
        return package_files(server, ref_id)
    if kind == "expert":
        return expert_files(server, ref_id)
    raise LookupError(kind)


def encode_bundle(
    kind: str, ref_id: str, meta: dict[str, Any], files: list[tuple[str, bytes]]
) -> dict[str, Any]:
    total = sum(len(d) for _, d in files)
    if total > MAX_BUNDLE_BYTES:
        raise ValueError(f"{meta.get('name')} is larger than {MAX_BUNDLE_BYTES // 1024 // 1024} MB")
    return {
        "kind": kind,
        "ref_id": ref_id,
        "meta": meta,
        "hash": content_hash(files, meta),
        "files": [{"path": p, "data": base64.b64encode(d).decode("ascii")} for p, d in files],
    }


# ── Installing on a work instance ────────────────────────────────────────────


def decode_files(bundle: dict[str, Any]) -> list[tuple[str, bytes]]:
    out = []
    for f in bundle.get("files") or []:
        path = str(f.get("path") or "")
        parts = Path(path).parts
        if not path or path.startswith(("/", "\\")) or ".." in parts:
            continue  # never write outside the item's own folder
        out.append((path, base64.b64decode(f.get("data") or "")))
    return out


def install_package(server: Any, bundle: dict[str, Any], local_id: str | None) -> str:
    """Create or update a local skill package from a bundle; returns its local id."""
    store = skill_store(server)
    repo = server.services.skill_package_repo
    meta = bundle.get("meta") or {}
    name = str(meta.get("name") or "公司技能包")
    row = repo.get(local_id) if local_id else None
    if row is None:
        existing = repo.get_by_name(name)
        if existing is not None:
            name = f"{name}（公司）"
            existing = repo.get_by_name(name)
        row = existing or store.create(
            name=name,
            description=str(meta.get("description") or ""),
            created_by="mindpool",
            icon_name=str(meta.get("icon_name") or ""),
            shared=True,
            copy_policy="snapshot",
            allow_download=True,
        )
    by_slug: dict[str, list[tuple[str, bytes]]] = {}
    for path, data in decode_files(bundle):
        slug, _, rel = path.partition("/")
        if slug and rel:
            by_slug.setdefault(slug, []).append((rel, data))
    for slug, files in by_slug.items():
        store.write_skill(row.id, slug, files)
    for summary in store.list_skill_summaries(row.id):
        slug = str(summary.get("slug") or "")
        if slug and slug not in by_slug:
            store.delete_skill(row.id, slug)
    return str(row.id)


def install_expert(server: Any, bundle: dict[str, Any], local_id: str | None) -> str:
    """Create or update a local published expert (a template employees install from)."""
    from octop.infra.agents.experts.snapshot_store import persist_snapshot_dir
    from octop.infra.utils.ulid import new_ulid

    repo = server.services.published_expert_repo
    meta = bundle.get("meta") or {}
    row = repo.get(local_id) if local_id else None
    if row is None:
        slug = str(meta.get("slug") or "") or f"company-{new_ulid().lower()}"
        if repo.get_by_slug(slug) is not None:
            slug = f"{slug}-company"
        row = repo.create(
            id=str(new_ulid()),
            slug=slug,
            name=str(meta.get("name") or "公司专家"),
            description=str(meta.get("description") or ""),
            created_by="mindpool",
            icon_name=str(meta.get("icon_name") or ""),
            color=str(meta.get("color") or ""),
        )
    staging = Path(tempfile.mkdtemp(prefix="mindpool-expert-"))
    try:
        for path, data in decode_files(bundle):
            target = staging / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        persist_snapshot_dir(server.services.control_file_repo, row.id, staging)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    repo.update_snapshot_meta(
        row.id,
        name=str(meta.get("name") or row.name),
        description=str(meta.get("description") or ""),
        icon_name=str(meta.get("icon_name") or ""),
        color=str(meta.get("color") or ""),
    )
    return str(row.id)


def install(server: Any, bundle: dict[str, Any], local_id: str | None) -> str:
    if bundle.get("kind") == "skill_package":
        return install_package(server, bundle, local_id)
    if bundle.get("kind") == "expert":
        return install_expert(server, bundle, local_id)
    raise ValueError(f"unknown catalog item kind {bundle.get('kind')!r}")
