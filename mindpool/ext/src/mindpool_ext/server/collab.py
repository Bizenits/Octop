"""Collaboration (batch 15): archived results, team space, read-only links, server jobs.

- Archive: an employee sends chosen result files of a project to the company
  server. The owner keeps a list of them; files live under the server's data
  folder, not in the database.
- Team space: an archive the owner puts there is readable by the members of
  the owner's departments.
- Read-only link: the owner makes a link any signed-in colleague can open
  until it expires or is revoked. Every view by someone else is logged.
- Server jobs: the company runs a prompt on a schedule with the analysis model,
  optionally with company knowledge, and posts the answer to the team space of
  chosen departments and to the chat robots.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import secrets
import shutil
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, Field

from octop.infra.utils.ulid import new_ulid

from ..settings import mindpool_dir
from .store import now

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_ARCHIVE_BYTES = 60 * 1024 * 1024
MAX_FILES = 50
MAX_SHARE_DAYS = 90
CHECK_EVERY = 60

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_archives (
        id           TEXT PRIMARY KEY,
        ts           BIGINT NOT NULL,
        user_id      BIGINT NOT NULL,
        device_id    TEXT NOT NULL DEFAULT '',
        project_name TEXT NOT NULL DEFAULT '',
        title        TEXT NOT NULL,
        note         TEXT NOT NULL DEFAULT '',
        files        TEXT NOT NULL DEFAULT '[]',
        size         BIGINT NOT NULL DEFAULT 0,
        team         INTEGER NOT NULL DEFAULT 0,
        group_ids    TEXT NOT NULL DEFAULT '[]',
        source       TEXT NOT NULL DEFAULT 'employee'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_archives_user ON mindpool_archives(user_id, ts)",
    """CREATE TABLE IF NOT EXISTS mindpool_archive_links (
        token_hash TEXT PRIMARY KEY,
        archive_id TEXT NOT NULL,
        created_by BIGINT NOT NULL,
        created_at BIGINT NOT NULL,
        expires_at BIGINT NOT NULL,
        revoked_at BIGINT NOT NULL DEFAULT 0,
        views      BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_archive_links_a ON mindpool_archive_links(archive_id)",
    """CREATE TABLE IF NOT EXISTS mindpool_jobs (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        body        TEXT NOT NULL,
        enabled     INTEGER NOT NULL DEFAULT 1,
        next_at     BIGINT NOT NULL DEFAULT 0,
        created_at  BIGINT NOT NULL,
        created_by  BIGINT NOT NULL DEFAULT 0,
        updated_at  BIGINT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_job_runs (
        id          TEXT PRIMARY KEY,
        job_id      TEXT NOT NULL,
        started_at  BIGINT NOT NULL,
        finished_at BIGINT NOT NULL DEFAULT 0,
        status      TEXT NOT NULL DEFAULT 'running',
        trigger     TEXT NOT NULL DEFAULT 'schedule',
        output      TEXT NOT NULL DEFAULT '',
        archive_id  TEXT NOT NULL DEFAULT '',
        error       TEXT NOT NULL DEFAULT '',
        tokens      BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_job_runs_job ON mindpool_job_runs(job_id, started_at)",
)


class CollabError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _rows(cur: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def clean_path(path: str) -> str:
    """A safe relative file name for an archived file, or "" when it is not one."""
    p = PurePosixPath(str(path).replace("\\", "/").lstrip("/"))
    parts = [x for x in p.parts if x not in ("", ".")]
    if not parts or ".." in parts or any(x.startswith(".") for x in parts):
        return ""
    return "/".join(parts)[:300]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ── server jobs ──────────────────────────────────────────────────────────────


class JobSchedule(BaseModel):
    kind: Literal["daily", "weekdays", "weekly", "hours"] = "weekdays"
    time: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekday: int = Field(default=0, ge=0, le=6, description="0 is Monday; for weekly.")
    every_hours: int = Field(default=24, ge=1, le=168, description="For hours.")


class JobBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    prompt: str = Field(min_length=1, max_length=8000)
    schedule: JobSchedule = Field(default_factory=JobSchedule)
    use_knowledge: bool = Field(
        default=False, description="Search company knowledge with the prompt and add the results."
    )
    knowledge_query: str = Field(default="", max_length=500)
    group_ids: list[str] = Field(
        default_factory=list, max_length=200, description="Team spaces the answer goes to."
    )
    robots: bool = Field(default=False, description="Also send the answer to the chat robots.")
    enabled: bool = True


def next_run(s: JobSchedule, after: datetime) -> datetime:
    """The first time strictly after ``after`` (an aware datetime) the job is due."""
    if s.kind == "hours":
        return after + timedelta(hours=s.every_hours)
    hh, mm = (int(x) for x in s.time.split(":"))
    day = after.replace(hour=hh, minute=mm, second=0, microsecond=0)
    for _ in range(15):
        ok = day > after and (
            s.kind == "daily"
            or (s.kind == "weekdays" and day.weekday() < 5)
            or (s.kind == "weekly" and day.weekday() == s.weekday)
        )
        if ok:
            return day
        day = day + timedelta(days=1)
    return after + timedelta(days=1)


class Collab:
    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._db = rt.server.services.db
        self._task: asyncio.Task[None] | None = None
        self._running: set[str] = set()
        self._tasks: set[asyncio.Task[Any]] = set()

    @property
    def root(self) -> Path:
        return mindpool_dir() / "archives"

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

    # ── archives ──────────────────────────────────────────────────────────

    def create_archive(
        self,
        *,
        user_id: int,
        title: str,
        files: list[dict[str, Any]],
        device_id: str = "",
        project_name: str = "",
        note: str = "",
        team: bool = False,
        source: str = "employee",
        group_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        if not files:
            raise CollabError("没有选文件")
        if len(files) > MAX_FILES:
            raise CollabError(f"一次最多归档 {MAX_FILES} 个文件")
        decoded: list[tuple[str, bytes]] = []
        seen: set[str] = set()
        for f in files:
            path = clean_path(str(f.get("path") or ""))
            if not path or path in seen:
                raise CollabError(f"文件名不对：{f.get('path')}")
            seen.add(path)
            data = (
                f["content"]
                if isinstance(f.get("content"), bytes)
                else base64.b64decode(str(f.get("data") or ""))
            )
            if len(data) > MAX_FILE_BYTES:
                raise CollabError(f"{path} 超过 {MAX_FILE_BYTES // 1024 // 1024} MB")
            decoded.append((path, data))
        total = sum(len(d) for _, d in decoded)
        if total > MAX_ARCHIVE_BYTES:
            raise CollabError(f"一次归档不能超过 {MAX_ARCHIVE_BYTES // 1024 // 1024} MB")
        if group_ids is None:
            group_ids = [d.group_id for d in self.rt.departments.of_user(user_id)] if team else []
        aid = str(new_ulid())
        folder = self.root / aid
        folder.mkdir(parents=True, exist_ok=True)
        meta = []
        try:
            for i, (path, data) in enumerate(decoded):
                (folder / str(i)).write_bytes(data)
                meta.append(
                    {"path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                )
            with self._db.transaction() as conn:
                conn.execute(
                    "INSERT INTO mindpool_archives(id, ts, user_id, device_id, project_name, "
                    "title, note, files, size, team, group_ids, source) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        aid,
                        now(),
                        user_id,
                        device_id,
                        project_name[:200],
                        title.strip()[:200] or project_name[:200] or "归档",
                        note[:2000],
                        json.dumps(meta, ensure_ascii=False),
                        total,
                        1 if group_ids else 0,
                        json.dumps(group_ids),
                        source,
                    ),
                )
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return self.archive(aid) or {}

    def _shape(self, r: dict[str, Any]) -> dict[str, Any]:
        r = dict(r)
        r["files"] = json.loads(r.get("files") or "[]")
        r["group_ids"] = json.loads(r.get("group_ids") or "[]")
        r["team"] = bool(r.get("team"))
        r["user_label"] = self.rt.user_label(int(r["user_id"])) if int(r["user_id"]) else ""
        names = {d.group_id: d.name for d in self.rt.departments.all()}
        r["groups"] = [names.get(g, g) for g in r["group_ids"]]
        return r

    def archive(self, aid: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM mindpool_archives WHERE id = ?", (aid,)).fetchone()
        return self._shape(dict(row)) if row else None

    def mine(self, user_id: int) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = _rows(
                conn.execute(
                    "SELECT * FROM mindpool_archives WHERE user_id = ? ORDER BY ts DESC LIMIT 500",
                    (user_id,),
                )
            )
        out = [self._shape(r) for r in rows]
        links = self._links_by_archive([r["id"] for r in out])
        for r in out:
            r["links"] = links.get(r["id"], [])
        return out

    def team(self, user_id: int) -> list[dict[str, Any]]:
        mine = {d.group_id for d in self.rt.departments.of_user(user_id)}
        if not mine:
            return []
        with self._db.connect() as conn:
            rows = _rows(
                conn.execute(
                    "SELECT * FROM mindpool_archives WHERE team = 1 ORDER BY ts DESC LIMIT 2000"
                )
            )
        out = []
        for r in rows:
            shaped = self._shape(r)
            if mine & set(shaped["group_ids"]):
                out.append(shaped)
        return out[:500]

    def all(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = _rows(
                conn.execute("SELECT * FROM mindpool_archives ORDER BY ts DESC LIMIT ?", (limit,))
            )
        return [self._shape(r) for r in rows]

    def can_read(self, archive: dict[str, Any], user_id: int) -> bool:
        if int(archive["user_id"]) == user_id:
            return True
        mine = {d.group_id for d in self.rt.departments.of_user(user_id)}
        return bool(archive["team"] and mine & set(archive["group_ids"]))

    def file(self, archive: dict[str, Any], n: int) -> tuple[str, bytes]:
        if n < 0 or n >= len(archive["files"]):
            raise CollabError("没有这个文件", 404)
        path = self.root / archive["id"] / str(n)
        if not path.is_file():
            raise CollabError("文件已不在服务器上", 404)
        return archive["files"][n]["path"], path.read_bytes()

    def set_team(self, aid: str, user_id: int, team: bool) -> dict[str, Any]:
        a = self.archive(aid)
        if a is None or int(a["user_id"]) != user_id:
            raise CollabError("找不到这份归档", 404)
        groups = [d.group_id for d in self.rt.departments.of_user(user_id)] if team else []
        if team and not groups:
            raise CollabError("你还不在任何部门里，团队空间里没人能看到")
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE mindpool_archives SET team = ?, group_ids = ? WHERE id = ?",
                (1 if team else 0, json.dumps(groups), aid),
            )
        return self.archive(aid) or {}

    def delete(self, aid: str, user_id: int | None) -> None:
        a = self.archive(aid)
        if a is None or (user_id is not None and int(a["user_id"]) != user_id):
            raise CollabError("找不到这份归档", 404)
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_archive_links WHERE archive_id = ?", (aid,))
            conn.execute("DELETE FROM mindpool_archives WHERE id = ?", (aid,))
        shutil.rmtree(self.root / aid, ignore_errors=True)

    def purge_orphans(self) -> int:
        """Remove files whose archive row is gone (after an employee's data was erased)."""
        if not self.root.is_dir():
            return 0
        with self._db.connect() as conn:
            known = {r["id"] for r in _rows(conn.execute("SELECT id FROM mindpool_archives"))}
            conn.execute(
                "DELETE FROM mindpool_archive_links WHERE archive_id NOT IN "
                "(SELECT id FROM mindpool_archives)"
            )
        n = 0
        for d in self.root.iterdir():
            if d.is_dir() and d.name not in known:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        return n

    # ── read-only links ───────────────────────────────────────────────────

    def _links_by_archive(self, ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        with self._db.connect() as conn:
            rows = _rows(
                conn.execute(
                    "SELECT token_hash, archive_id, created_at, expires_at, revoked_at, views "
                    f"FROM mindpool_archive_links WHERE archive_id IN ({marks}) "
                    "ORDER BY created_at DESC",
                    tuple(ids),
                )
            )
        out: dict[str, list[dict[str, Any]]] = {}
        t = now()
        for r in rows:
            r["id"] = r.pop("token_hash")[:16]
            r["active"] = not r["revoked_at"] and r["expires_at"] > t
            out.setdefault(r.pop("archive_id"), []).append(r)
        return out

    def make_link(self, aid: str, user_id: int, days: int) -> str:
        a = self.archive(aid)
        if a is None or int(a["user_id"]) != user_id:
            raise CollabError("找不到这份归档", 404)
        days = max(1, min(days, MAX_SHARE_DAYS))
        token = "mpa_" + secrets.token_urlsafe(24)
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_archive_links(token_hash, archive_id, created_by, "
                "created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                (hash_token(token), aid, user_id, now(), now() + days * 86400),
            )
        return token

    def revoke_links(self, aid: str, user_id: int) -> int:
        a = self.archive(aid)
        if a is None or int(a["user_id"]) != user_id:
            raise CollabError("找不到这份归档", 404)
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE mindpool_archive_links SET revoked_at = ? "
                "WHERE archive_id = ? AND revoked_at = 0",
                (now(), aid),
            )
            return int(getattr(cur, "rowcount", 0) or 0)

    def by_link(self, token: str) -> dict[str, Any]:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM mindpool_archive_links WHERE token_hash = ?", (hash_token(token),)
            ).fetchone()
        link = dict(row) if row else None
        if link is None or link["revoked_at"]:
            raise CollabError("链接不存在或已撤销", 404)
        if link["expires_at"] <= now():
            raise CollabError("链接已过期", 410)
        a = self.archive(link["archive_id"])
        if a is None:
            raise CollabError("这份归档已删除", 404)
        return a

    def note_view(self, archive: dict[str, Any], viewer_id: int, how: str, token: str = "") -> None:
        """Views by someone other than the owner are logged like record views."""
        if int(archive["user_id"]) == viewer_id:
            return
        self.rt.store.log_record_view(
            viewer_id=viewer_id,
            owner_id=int(archive["user_id"]),
            record_id=f"archive:{archive['id']}",
            action=how,
        )
        if token:
            with self._db.transaction() as conn:
                conn.execute(
                    "UPDATE mindpool_archive_links SET views = views + 1 WHERE token_hash = ?",
                    (hash_token(token),),
                )

    # ── server jobs ───────────────────────────────────────────────────────

    def _tz(self) -> Any:
        return self.rt.local_midnight().tzinfo

    def jobs(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = _rows(conn.execute("SELECT * FROM mindpool_jobs ORDER BY created_at"))
            last = _rows(
                conn.execute(
                    "SELECT job_id, status, started_at, error FROM mindpool_job_runs "
                    "ORDER BY started_at DESC"
                )
            )
        latest: dict[str, dict[str, Any]] = {}
        for r in last:
            latest.setdefault(r["job_id"], r)
        out = []
        for r in rows:
            body = json.loads(r.pop("body"))
            out.append(
                {
                    **r,
                    **body,
                    "enabled": bool(r["enabled"]),
                    "running": r["id"] in self._running,
                    "last": latest.get(r["id"]),
                }
            )
        return out

    def job(self, jid: str) -> dict[str, Any] | None:
        return next((j for j in self.jobs() if j["id"] == jid), None)

    def save_job(self, body: JobBody, user_id: int, jid: str = "") -> dict[str, Any]:
        t = now()
        due = int(next_run(body.schedule, datetime.now(self._tz())).timestamp())
        data = json.dumps(body.model_dump(exclude={"enabled"}), ensure_ascii=False)
        with self._db.transaction() as conn:
            if jid:
                cur = conn.execute(
                    "UPDATE mindpool_jobs SET name = ?, body = ?, enabled = ?, next_at = ?, "
                    "updated_at = ? WHERE id = ?",
                    (body.name, data, 1 if body.enabled else 0, due, t, jid),
                )
                if not int(getattr(cur, "rowcount", 1) or 0):
                    raise CollabError("没有这个定时任务", 404)
            else:
                jid = str(new_ulid())
                conn.execute(
                    "INSERT INTO mindpool_jobs(id, name, body, enabled, next_at, created_at, "
                    "created_by, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (jid, body.name, data, 1 if body.enabled else 0, due, t, user_id, t),
                )
        return self.job(jid) or {}

    def delete_job(self, jid: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_job_runs WHERE job_id = ?", (jid,))
            conn.execute("DELETE FROM mindpool_jobs WHERE id = ?", (jid,))

    def job_runs(self, jid: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            return _rows(
                conn.execute(
                    "SELECT * FROM mindpool_job_runs WHERE job_id = ? "
                    "ORDER BY started_at DESC LIMIT ?",
                    (jid, limit),
                )
            )

    def kick(self, jid: str, trigger: str = "manual") -> None:
        job = self.job(jid)
        if job is None:
            raise CollabError("没有这个定时任务", 404)
        if jid in self._running:
            raise CollabError("这个任务正在运行", 409)
        self._running.add(jid)
        task = asyncio.create_task(self.run_job(job, trigger))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def run_job(self, job: dict[str, Any], trigger: str) -> dict[str, Any]:
        from .ops import ask_model

        self._running.add(job["id"])
        rid = str(new_ulid())
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_job_runs(id, job_id, started_at, trigger) VALUES (?, ?, ?, ?)",
                (rid, job["id"], now(), trigger),
            )
        status, output, error, archive_id = "ok", "", "", ""
        try:
            s = self.rt.analyzer.settings()
            provider = next((p for p in self.rt.provider_rows() if p.name == s.provider), None)
            if not s.model or provider is None or not provider.api_key:
                raise RuntimeError("定时任务用公司的分析模型，请先在“分析”里选好模型")
            question = job["prompt"]
            if job.get("use_knowledge"):
                found = await self.rt.knowledge.search(
                    int(job.get("created_by") or 0) or 0,
                    job.get("knowledge_query") or job["prompt"][:200],
                    8,
                    via="job",
                )
                question = f"{question}\n\n以下是公司知识库的检索结果，可以引用：\n\n{found}"
            today = datetime.now(self._tz()).strftime("%Y-%m-%d %A")
            system = f"你是公司的 AI 助手，在服务器上按计划执行任务。今天是 {today}。直接给出结果。"
            output = await ask_model(
                self.rt.http(), provider, s.model, system, self.rt.dlp.clean_text(question)
            )
            if job.get("group_ids"):
                a = self.create_archive(
                    user_id=0,
                    title=f"{job['name']}（{datetime.now(self._tz()).strftime('%m-%d %H:%M')}）",
                    files=[{"path": f"{job['name']}.md", "content": output.encode("utf-8")}],
                    project_name="定时任务",
                    source="job",
                    group_ids=list(job["group_ids"]),
                )
                archive_id = a["id"]
            if job.get("robots"):
                await self.rt.alerts.broadcast(f"【{job['name']}】\n{output[:3500]}")
        except asyncio.CancelledError:
            status, error = "error", "服务器重启，任务中断"
            raise
        except Exception as exc:
            status, error = "error", str(exc)[:500]
            self.rt.alerts.notify(f"job-{rid}", f"定时任务「{job['name']}」失败：{error[:150]}")
        finally:
            self._running.discard(job["id"])
            with self._db.transaction() as conn:
                conn.execute(
                    "UPDATE mindpool_job_runs SET finished_at = ?, status = ?, output = ?, "
                    "archive_id = ?, error = ? WHERE id = ?",
                    (now(), status, output[:20000], archive_id, error, rid),
                )
        return {"id": rid, "status": status, "error": error, "archive_id": archive_id}

    async def run_due(self) -> int:
        t = now()
        ran = 0
        for job in self.jobs():
            if not job["enabled"] or job["running"] or job["next_at"] > t:
                continue
            s = JobSchedule.model_validate(job["schedule"])
            due = int(next_run(s, datetime.now(self._tz())).timestamp())
            with self._db.transaction() as conn:
                conn.execute("UPDATE mindpool_jobs SET next_at = ? WHERE id = ?", (due, job["id"]))
            await self.run_job(job, "schedule")
            ran += 1
        return ran

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(CHECK_EVERY)
            try:
                if self.rt.cluster.lead("server-jobs", CHECK_EVERY * 3):
                    await self.run_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("mindpool server jobs failed")
