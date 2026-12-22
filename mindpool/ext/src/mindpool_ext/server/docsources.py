"""Document sources (batch 15): Feishu and internal document servers into a knowledge base.

The admin points a source at one knowledge base on the company server. A sync
reads the source, adds new documents, replaces changed ones and removes the
ones that are gone. The knowledge base indexes them as usual, so company
knowledge search (in work mode and over MCP) finds them, each person still
limited to the bases they may read.

Sources:
- feishu_folder: a Feishu cloud-space folder and its subfolders; new-style
  documents are read as text, uploaded PDF / Word / PowerPoint / text files as
  they are.
- feishu_wiki: a Feishu wiki space; its documents as text.
- feishu_tasks: a Feishu task list, written as one Markdown document.
- webdav: a folder on an internal document server that speaks WebDAV
  (Nextcloud, Seafile, Synology, IIS, Apache, …).

Feishu reads with the app's tenant token: the app must be allowed to read the
folder, space or task list. Only the source's own documents are touched.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import posixpath
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import PurePosixPath
from typing import Any, Literal
from urllib.parse import unquote, urljoin, urlparse

import httpx
from pydantic import BaseModel, Field

from octop.infra.utils.ulid import new_ulid

from .store import now

logger = logging.getLogger(__name__)

Kind = Literal["feishu_folder", "feishu_wiki", "feishu_tasks", "webdav"]
KINDS: tuple[str, ...] = ("feishu_folder", "feishu_wiki", "feishu_tasks", "webdav")
FEISHU = "https://open.feishu.cn/open-apis"
MAX_DOCS = 5000
MAX_DOC_BYTES = 30 * 1024 * 1024
CHECK_EVERY = 600
# What a knowledge base indexes, apart from pictures (they need OCR).
SUFFIXES = {
    ".txt", ".md", ".markdown", ".rst", ".html", ".htm", ".json", ".yaml", ".yml", ".csv",
    ".tsv", ".pdf", ".doc", ".docx", ".pptx", ".xls", ".xlsx",
}  # fmt: skip

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_doc_sources (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        kind        TEXT NOT NULL,
        body        TEXT NOT NULL,
        kb_id       TEXT NOT NULL,
        enabled     INTEGER NOT NULL DEFAULT 1,
        created_at  BIGINT NOT NULL,
        updated_at  BIGINT NOT NULL,
        last_run_at BIGINT NOT NULL DEFAULT 0,
        last_status TEXT NOT NULL DEFAULT '',
        last_error  TEXT NOT NULL DEFAULT '',
        last_counts TEXT NOT NULL DEFAULT '{}'
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_doc_links (
        source_id   TEXT NOT NULL,
        external_id TEXT NOT NULL,
        doc_id      TEXT NOT NULL,
        path        TEXT NOT NULL DEFAULT '',
        version     TEXT NOT NULL DEFAULT '',
        updated_at  BIGINT NOT NULL,
        PRIMARY KEY (source_id, external_id)
    )""",
)


class SourceError(Exception):
    pass


class SourceBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Kind
    kb_id: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    interval_hours: int = Field(default=24, ge=1, le=24 * 7)
    # Feishu
    folder_token: str = Field(default="", max_length=200)
    space_id: str = Field(default="", max_length=200)
    tasklist_guid: str = Field(default="", max_length=200)
    app_id: str = Field(default="", max_length=200, description="Blank: the sign-in app.")
    app_secret: str = Field(default="", max_length=500, description="Write-only.")
    # WebDAV
    url: str = Field(default="", max_length=1000)
    username: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=500, description="Write-only.")
    prefix: str = Field(default="", max_length=200, description="Folder in the knowledge base.")


@dataclass
class SourceDoc:
    external_id: str
    path: str
    version: str
    fetch: Callable[[], Awaitable[bytes]]


def _ok_name(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in SUFFIXES


def _safe(name: str) -> str:
    out = "".join("_" if c in '/\\:*?"<>|\n\r\t' else c for c in name).strip(" .")
    return out[:120] or "未命名"


async def _json(resp: httpx.Response, where: str) -> dict[str, Any]:
    try:
        data = resp.json()
    except ValueError:
        raise SourceError(f"{where}：HTTP {resp.status_code}") from None
    if resp.status_code >= 400 or (isinstance(data, dict) and data.get("code", 0) not in (0, None)):
        msg = data.get("msg") if isinstance(data, dict) else ""
        raise SourceError(f"{where}：{msg or resp.status_code}")
    return data if isinstance(data, dict) else {}


def feishu_app(rt: Any) -> tuple[str, str]:
    """The company's Feishu app: the one in organization sync, else the Feishu sign-in one.

    Empty strings when there is none."""
    org = rt.orgsync.settings()
    if org.app.app_id and org.app.app_secret:
        return org.app.app_id, rt.orgsync._unseal(org.app.app_secret)
    row = rt.server.services.sso_repo.get_by_kind("feishu")
    if row is not None and row.client_id and row.client_secret_enc is not None:
        from octop.infra.auth.sso.crypto import decrypt_secret

        return str(row.client_id), str(
            decrypt_secret(rt.server.services.secret_repo, row.client_secret_enc)
        )
    return "", ""


async def feishu_token(http: httpx.AsyncClient, app_id: str, secret: str) -> str:
    data = await _json(
        await http.post(
            f"{FEISHU}/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": secret},
        ),
        "飞书取令牌",
    )
    token = str(data.get("tenant_access_token") or "")
    if not token:
        raise SourceError("飞书取令牌：没有拿到令牌")
    return token


async def _pages(
    http: httpx.AsyncClient, url: str, head: dict[str, str], params: dict[str, Any], where: str,
    key: str = "items",
) -> list[dict[str, Any]]:  # fmt: skip
    out: list[dict[str, Any]] = []
    page = ""
    for _ in range(500):
        p = {**params, **({"page_token": page} if page else {})}
        data = (await _json(await http.get(url, params=p, headers=head), where)).get("data") or {}
        out += data.get(key) or []
        if not data.get("has_more") or len(out) >= MAX_DOCS:
            break
        page = str(data.get("page_token") or data.get("next_page_token") or "")
    return out


def _raw_content(http: httpx.AsyncClient, head: dict[str, str], token: str) -> Callable[[], Awaitable[bytes]]:  # fmt: skip
    async def fetch() -> bytes:
        data = await _json(
            await http.get(f"{FEISHU}/docx/v1/documents/{token}/raw_content", headers=head),
            "飞书读文档",
        )
        return str((data.get("data") or {}).get("content") or "").encode("utf-8")

    return fetch


async def read_feishu_folder(http: httpx.AsyncClient, token: str, folder: str) -> list[SourceDoc]:
    head = {"Authorization": f"Bearer {token}"}
    out: list[SourceDoc] = []

    async def walk(ftoken: str, prefix: str, depth: int) -> None:
        if depth > 10 or len(out) >= MAX_DOCS:
            return
        items = await _pages(
            http, f"{FEISHU}/drive/v1/files", head,
            {"folder_token": ftoken, "page_size": 200}, "飞书列文件夹", key="files",
        )  # fmt: skip
        for f in items:
            name, kind, ftk = (
                _safe(str(f.get("name") or "")),
                f.get("type"),
                str(f.get("token") or ""),
            )
            version = str(f.get("modified_time") or "")
            path = posixpath.join(prefix, name) if prefix else name
            if kind == "folder":
                await walk(ftk, path, depth + 1)
            elif kind == "docx":
                out.append(
                    SourceDoc(f"docx:{ftk}", f"{path}.md", version, _raw_content(http, head, ftk))
                )
            elif kind == "file" and _ok_name(name):

                async def fetch(t: str = ftk) -> bytes:
                    resp = await http.get(f"{FEISHU}/drive/v1/files/{t}/download", headers=head)
                    if resp.status_code >= 400:
                        raise SourceError(f"飞书下载文件：HTTP {resp.status_code}")
                    return resp.content

                out.append(SourceDoc(f"file:{ftk}", path, version, fetch))

    await walk(folder, "", 0)
    return out


async def read_feishu_wiki(http: httpx.AsyncClient, token: str, space: str) -> list[SourceDoc]:
    head = {"Authorization": f"Bearer {token}"}
    out: list[SourceDoc] = []

    async def walk(parent: str, prefix: str, depth: int) -> None:
        if depth > 10 or len(out) >= MAX_DOCS:
            return
        params: dict[str, Any] = {"page_size": 50}
        if parent:
            params["parent_node_token"] = parent
        nodes = await _pages(
            http, f"{FEISHU}/wiki/v2/spaces/{space}/nodes", head, params, "飞书列知识空间"
        )
        for n in nodes:
            title = _safe(str(n.get("title") or ""))
            path = posixpath.join(prefix, title) if prefix else title
            if n.get("obj_type") == "docx":
                out.append(
                    SourceDoc(
                        f"wiki:{n.get('node_token')}",
                        f"{path}.md",
                        str(n.get("obj_edit_time") or ""),
                        _raw_content(http, head, str(n.get("obj_token") or "")),
                    )
                )
            if n.get("has_child"):
                await walk(str(n.get("node_token") or ""), path, depth + 1)

    await walk("", "", 0)
    return out


def tasks_markdown(name: str, tasks: list[dict[str, Any]]) -> str:
    def when(ms: Any) -> str:
        try:
            return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d")
        except (TypeError, ValueError, OSError):
            return ""

    lines = [f"# {name}", ""]
    for t in tasks:
        done = bool(t.get("completed_at") and str(t.get("completed_at")) != "0")
        due = when((t.get("due") or {}).get("timestamp"))
        who = "、".join(
            str(m.get("name") or m.get("id") or "")
            for m in (t.get("members") or [])
            if m.get("role") == "assignee"
        )
        extra = "；".join(
            x for x in (f"截止 {due}" if due else "", f"负责 {who}" if who else "") if x
        )
        lines.append(
            f"- [{'x' if done else ' '}] {t.get('summary') or ''}"
            + (f"（{extra}）" if extra else "")
        )
        desc = str(t.get("description") or "").strip()
        if desc:
            lines.append(f"  {desc[:500]}")
    return "\n".join(lines) + "\n"


async def read_feishu_tasks(http: httpx.AsyncClient, token: str, guid: str) -> list[SourceDoc]:
    head = {"Authorization": f"Bearer {token}"}
    info = await _json(
        await http.get(f"{FEISHU}/task/v2/tasklists/{guid}", headers=head), "飞书读清单"
    )
    name = _safe(str(((info.get("data") or {}).get("tasklist") or {}).get("name") or "任务清单"))
    tasks = await _pages(
        http, f"{FEISHU}/task/v2/tasklists/{guid}/tasks", head, {"page_size": 100}, "飞书列任务"
    )
    text = tasks_markdown(name, tasks).encode("utf-8")
    version = str(hash(text))

    async def fetch() -> bytes:
        return text

    return [SourceDoc(f"tasks:{guid}", f"{name}.md", version, fetch)]


def parse_propfind(xml: bytes, base: str) -> list[dict[str, Any]]:
    """Entries of a WebDAV multistatus answer: href, folder or not, size, etag, modified."""
    ns = {"d": "DAV:"}
    out = []
    root = ET.fromstring(xml)
    for r in root.findall("d:response", ns):
        href = unquote(r.findtext("d:href", default="", namespaces=ns))
        prop = r.find("d:propstat/d:prop", ns)
        if prop is None:
            continue
        folder = prop.find("d:resourcetype/d:collection", ns) is not None
        modified = prop.findtext("d:getlastmodified", default="", namespaces=ns)
        with contextlib.suppress(TypeError, ValueError):
            modified = str(int(parsedate_to_datetime(modified).timestamp()))
        out.append(
            {
                "href": urlparse(urljoin(base, href)).path,
                "folder": folder,
                "size": int(prop.findtext("d:getcontentlength", default="0", namespaces=ns) or 0),
                "version": prop.findtext("d:getetag", default="", namespaces=ns) or modified,
            }
        )
    return out


async def read_webdav(
    http: httpx.AsyncClient, url: str, username: str, password: str
) -> list[SourceDoc]:
    auth = httpx.BasicAuth(username, password) if username else None
    start = url if url.endswith("/") else url + "/"
    origin = f"{urlparse(start).scheme}://{urlparse(start).netloc}"
    root_path = urlparse(start).path
    out: list[SourceDoc] = []
    body = (
        '<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/>'
        "<d:getcontentlength/><d:getetag/><d:getlastmodified/></d:prop></d:propfind>"
    )

    async def walk(path: str, depth: int) -> None:
        if depth > 10 or len(out) >= MAX_DOCS:
            return
        resp = await http.request(
            "PROPFIND",
            origin + path,
            content=body,
            headers={"Depth": "1", "Content-Type": "application/xml"},
            auth=auth,
        )
        if resp.status_code in (401, 403):
            raise SourceError("文档服务器拒绝了账号或密码")
        if resp.status_code >= 400:
            raise SourceError(f"文档服务器列目录：HTTP {resp.status_code}")
        for e in parse_propfind(resp.content, origin + path):
            href = e["href"]
            if href.rstrip("/") == path.rstrip("/"):
                continue
            rel = href[len(root_path) :] if href.startswith(root_path) else href.lstrip("/")
            rel = rel.strip("/")
            if not rel or any(p.startswith(".") for p in rel.split("/")):
                continue
            if e["folder"]:
                await walk(href if href.endswith("/") else href + "/", depth + 1)
            elif _ok_name(rel) and e["size"] <= MAX_DOC_BYTES:

                async def fetch(h: str = href) -> bytes:
                    r = await http.get(origin + h, auth=auth)
                    if r.status_code >= 400:
                        raise SourceError(f"文档服务器下载：HTTP {r.status_code}")
                    return r.content

                out.append(SourceDoc(f"dav:{rel}", rel, str(e["version"]), fetch))

    await walk(root_path, 0)
    return out


class DocSources:
    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._db = rt.server.services.db
        self._running: set[str] = set()
        self._task: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[Any]] = set()

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        for t in [self._task, *self._tasks]:
            if t is not None:
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t
        self._task = None
        self._tasks.clear()

    # ── settings ──────────────────────────────────────────────────────────

    def _seal(self, plain: str) -> str:
        return self.rt.orgsync._seal(plain) if plain else ""

    def _unseal(self, stored: str) -> str:
        return self.rt.orgsync._unseal(stored) if stored else ""

    def sources(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM mindpool_doc_sources ORDER BY created_at"
            ).fetchall()]  # fmt: skip
            counts = {
                dict(r)["source_id"]: int(dict(r)["n"])
                for r in conn.execute(
                    "SELECT source_id, COUNT(*) AS n FROM mindpool_doc_links GROUP BY source_id"
                ).fetchall()
            }
        names = {b.id: b.name for b in self.rt.server.services.knowledge_repo.list_all()}
        out = []
        for r in rows:
            body = json.loads(r.pop("body"))
            body["has_secret"] = bool(body.pop("app_secret", ""))
            body["has_password"] = bool(body.pop("password", ""))
            out.append(
                {
                    **r,
                    **body,
                    "enabled": bool(r["enabled"]),
                    "last_counts": json.loads(r.get("last_counts") or "{}"),
                    "documents": counts.get(r["id"], 0),
                    "kb_name": names.get(r["kb_id"], ""),
                    "running": r["id"] in self._running,
                }
            )
        return out

    def _raw(self, sid: str) -> tuple[dict[str, Any], SourceBody] | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM mindpool_doc_sources WHERE id = ?", (sid,)).fetchone()
        if row is None:
            return None
        r = dict(row)
        body = {
            **json.loads(r["body"]),
            "name": r["name"],
            "kind": r["kind"],
            "kb_id": r["kb_id"],
            "enabled": bool(r["enabled"]),
        }
        return r, SourceBody.model_validate(body)

    def save(self, body: SourceBody, sid: str = "") -> dict[str, Any]:
        if self.rt.server.services.knowledge_repo.get_base(body.kb_id) is None:
            raise SourceError("没有这个知识库")
        need = {
            "feishu_folder": body.folder_token,
            "feishu_wiki": body.space_id,
            "feishu_tasks": body.tasklist_guid,
            "webdav": body.url,
        }[body.kind]
        if not need:
            raise SourceError("请填写文件夹、知识空间、任务清单或服务器地址")
        if body.kind == "webdav" and urlparse(body.url).scheme not in ("http", "https"):
            raise SourceError("服务器地址要以 http:// 或 https:// 开头")
        prior = self._raw(sid) if sid else None
        old = prior[1] if prior else None
        if old is not None:
            if not body.app_secret and body.app_id == old.app_id:
                body.app_secret = old.app_secret
            elif body.app_secret:
                body.app_secret = self._seal(body.app_secret)
            if not body.password and body.url == old.url and body.username == old.username:
                body.password = old.password
            elif body.password:
                body.password = self._seal(body.password)
        else:
            body.app_secret = self._seal(body.app_secret)
            body.password = self._seal(body.password)
        data = json.dumps(body.model_dump(exclude={"name", "kind", "kb_id", "enabled"}))
        t = now()
        with self._db.transaction() as conn:
            if sid:
                conn.execute(
                    "UPDATE mindpool_doc_sources SET name = ?, kind = ?, body = ?, kb_id = ?, "
                    "enabled = ?, updated_at = ? WHERE id = ?",
                    (body.name, body.kind, data, body.kb_id, 1 if body.enabled else 0, t, sid),
                )
            else:
                sid = str(new_ulid())
                conn.execute(
                    "INSERT INTO mindpool_doc_sources(id, name, kind, body, kb_id, enabled, "
                    "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (sid, body.name, body.kind, data, body.kb_id, 1 if body.enabled else 0, t, t),
                )
        return next(s for s in self.sources() if s["id"] == sid)

    def delete(self, sid: str, *, remove_documents: bool) -> int:
        removed = 0
        raw = self._raw(sid)
        if raw is None:
            raise SourceError("没有这个文档源")
        if remove_documents:
            for link in self._links(sid).values():
                with contextlib.suppress(Exception):
                    self._delete_doc(raw[0]["kb_id"], link["doc_id"])
                    removed += 1
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_doc_links WHERE source_id = ?", (sid,))
            conn.execute("DELETE FROM mindpool_doc_sources WHERE id = ?", (sid,))
        return removed

    # ── sync ──────────────────────────────────────────────────────────────

    def _links(self, sid: str) -> dict[str, dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mindpool_doc_links WHERE source_id = ?", (sid,)
            ).fetchall()
        return {dict(r)["external_id"]: dict(r) for r in rows}

    def _service(self) -> Any:
        from octop.infra.knowledge.service import KnowledgeService

        return KnowledgeService(self.rt.server.services)

    def _owner(self, kb_id: str) -> int:
        base = self.rt.server.services.knowledge_repo.get_base(kb_id)
        return int(getattr(base, "owner_user_id", 0) or 0)

    def _delete_doc(self, kb_id: str, doc_id: str) -> None:
        self._service().delete_document(
            kb_id, doc_id, actor_user_id=self._owner(kb_id), is_admin=True
        )

    def _index(self, kb_id: str, doc_id: str) -> None:
        """Start indexing; called on the event loop, which the index job runs on."""
        from octop.infra.knowledge.jobs import enqueue_index_document

        enqueue_index_document(self.rt.server.services, kb_id, doc_id)

    def _put_doc(self, kb_id: str, path: str, content: bytes) -> str:
        doc = self._service().upload_document(
            kb_id,
            actor_user_id=self._owner(kb_id),
            filename=PurePosixPath(path).name,
            content_type="",
            content=content,
            is_admin=True,
            path=path,
        )
        return str(doc.id)

    async def read(self, body: SourceBody) -> list[SourceDoc]:
        http = self.rt.http()
        if body.kind == "webdav":
            return await read_webdav(http, body.url, body.username, self._unseal(body.password))
        app_id, secret = body.app_id, self._unseal(body.app_secret)
        if not app_id:
            app_id, secret = feishu_app(self.rt)
        if not app_id or not secret:
            raise SourceError("没有可用的飞书应用：请在这里或“组织同步”里填 App ID 和 Secret")
        token = await feishu_token(http, app_id, secret)
        if body.kind == "feishu_folder":
            return await read_feishu_folder(http, token, body.folder_token)
        if body.kind == "feishu_wiki":
            return await read_feishu_wiki(http, token, body.space_id)
        return await read_feishu_tasks(http, token, body.tasklist_guid)

    def kick(self, sid: str) -> None:
        if self._raw(sid) is None:
            raise SourceError("没有这个文档源")
        if sid in self._running:
            raise SourceError("正在同步，请稍等")
        self._running.add(sid)
        task = asyncio.create_task(self.sync(sid))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def sync(self, sid: str) -> dict[str, Any]:
        raw = self._raw(sid)
        if raw is None:
            raise SourceError("没有这个文档源")
        row, body = raw
        kb_id = row["kb_id"]
        self._running.add(sid)
        counts = {"found": 0, "added": 0, "updated": 0, "removed": 0, "failed": 0}
        status, error = "ok", ""
        try:
            docs = await self.read(body)
            counts["found"] = len(docs)
            links = self._links(sid)
            seen: set[str] = set()
            prefix = body.prefix.strip("/")
            for d in docs:
                seen.add(d.external_id)
                link = links.get(d.external_id)
                path = f"{prefix}/{d.path}" if prefix else d.path
                if link and link["version"] == d.version and link["path"] == path:
                    continue
                try:
                    content = await d.fetch()
                    if len(content) > MAX_DOC_BYTES:
                        raise SourceError("文件太大")
                    if link:
                        with contextlib.suppress(LookupError):
                            await asyncio.to_thread(self._delete_doc, kb_id, link["doc_id"])
                    doc_id = await asyncio.to_thread(self._put_doc, kb_id, path, content)
                    with contextlib.suppress(Exception):
                        self._index(kb_id, doc_id)
                except Exception as exc:
                    counts["failed"] += 1
                    error = error or f"{d.path}：{exc}"[:300]
                    continue
                with self._db.transaction() as conn:
                    conn.execute(
                        "DELETE FROM mindpool_doc_links WHERE source_id = ? AND external_id = ?",
                        (sid, d.external_id),
                    )
                    conn.execute(
                        "INSERT INTO mindpool_doc_links(source_id, external_id, doc_id, path, "
                        "version, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (sid, d.external_id, doc_id, path, d.version, now()),
                    )
                counts["updated" if link else "added"] += 1
            for ext, link in links.items():
                if ext in seen:
                    continue
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(self._delete_doc, kb_id, link["doc_id"])
                with self._db.transaction() as conn:
                    conn.execute(
                        "DELETE FROM mindpool_doc_links WHERE source_id = ? AND external_id = ?",
                        (sid, ext),
                    )
                counts["removed"] += 1
            if counts["failed"]:
                status = "partial"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            status, error = "failed", str(exc)[:500]
            self.rt.alerts.notify(
                f"docsrc-{sid}-{now() // 3600}", f"文档源「{row['name']}」同步失败：{error[:150]}"
            )
        finally:
            self._running.discard(sid)
            with self._db.transaction() as conn:
                conn.execute(
                    "UPDATE mindpool_doc_sources SET last_run_at = ?, last_status = ?, "
                    "last_error = ?, last_counts = ? WHERE id = ?",
                    (now(), status, error, json.dumps(counts), sid),
                )
        return {"status": status, "error": error, **counts}

    async def run_due(self) -> int:
        ran = 0
        for s in self.sources():
            due = now() - int(s["last_run_at"]) >= int(s.get("interval_hours") or 24) * 3600
            if s["enabled"] and due and not s["running"]:
                await self.sync(s["id"])
                ran += 1
        return ran

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(CHECK_EVERY)
            try:
                if self.rt.cluster.lead("doc-sources", 3600):
                    await self.run_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("mindpool document sources failed")
