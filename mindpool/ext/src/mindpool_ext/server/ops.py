"""Operations and quality (batch 14).

- Feedback: an employee marks an answer good or bad, with a comment; the
  company sees it in a ledger and marks each item handled.
- Overview: how much the company uses Mindpool, over days.
- Catalog stages: a skill package or expert goes to pilot departments first,
  and becomes official for everyone it is meant for once its evaluation passes.
- Evaluation sets: questions with words the answer must or must not contain,
  run against the item with the company's analysis model.
- Citations: answers mark the company knowledge they used; records show them.
- Skill submissions: an employee shares a skill package from their computer;
  the company reviews it and publishes it to chosen departments.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from octop.infra.utils.ulid import new_ulid

from . import blobstore
from .store import now

logger = logging.getLogger(__name__)

SETTINGS_NAME = "ops"
Stage = Literal["pilot", "official"]
MAX_COMMENT = 2000
MAX_TEXT = 4000
MAX_CASES = 50
MAX_SUBMISSION_BYTES = 8 * 1024 * 1024
PROMPT_CAP = 24000

# Answers mark company knowledge they used this way (see CITE_HINT).
CITATION = re.compile(r"【(?:公司知识|知识)[:：]\s*([^】\n]{1,120})】")
CITE_HINT = (
    "\n\n（回答里用到上面哪一条，就在那句话后面标注【公司知识：标题】，"
    "标题照抄上面的；没用到就不要标注。）"
)

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_feedback (
        id            TEXT PRIMARY KEY,
        ts            BIGINT NOT NULL,
        user_id       BIGINT NOT NULL,
        device_id     TEXT NOT NULL,
        project_name  TEXT NOT NULL DEFAULT '',
        thread_id     TEXT NOT NULL,
        turn_at       BIGINT NOT NULL,
        question      TEXT NOT NULL DEFAULT '',
        answer        TEXT NOT NULL DEFAULT '',
        agent_name    TEXT NOT NULL DEFAULT '',
        rating        TEXT NOT NULL,
        comment       TEXT NOT NULL DEFAULT '',
        status        TEXT NOT NULL DEFAULT 'open',
        note          TEXT NOT NULL DEFAULT '',
        handled_by    BIGINT NOT NULL DEFAULT 0,
        handled_at    BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_feedback_ts ON mindpool_feedback(ts)",
    """CREATE UNIQUE INDEX IF NOT EXISTS idx_mindpool_feedback_turn
        ON mindpool_feedback(device_id, thread_id, turn_at)""",
    """CREATE TABLE IF NOT EXISTS mindpool_catalog_stage (
        kind            TEXT NOT NULL,
        ref_id          TEXT NOT NULL,
        stage           TEXT NOT NULL DEFAULT 'official',
        pilot_group_ids TEXT NOT NULL DEFAULT '[]',
        updated_at      BIGINT NOT NULL,
        updated_by      BIGINT NOT NULL DEFAULT 0,
        PRIMARY KEY (kind, ref_id)
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_eval_cases (
        id           TEXT PRIMARY KEY,
        kind         TEXT NOT NULL,
        ref_id       TEXT NOT NULL,
        question     TEXT NOT NULL,
        must_include TEXT NOT NULL DEFAULT '[]',
        must_not     TEXT NOT NULL DEFAULT '[]',
        created_at   BIGINT NOT NULL,
        created_by   BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_eval_cases_item ON mindpool_eval_cases(kind, ref_id)",
    """CREATE TABLE IF NOT EXISTS mindpool_eval_runs (
        id          TEXT PRIMARY KEY,
        kind        TEXT NOT NULL,
        ref_id      TEXT NOT NULL,
        started_at  BIGINT NOT NULL,
        finished_at BIGINT NOT NULL DEFAULT 0,
        status      TEXT NOT NULL DEFAULT 'running',
        passed      BIGINT NOT NULL DEFAULT 0,
        total       BIGINT NOT NULL DEFAULT 0,
        results     TEXT NOT NULL DEFAULT '[]',
        model       TEXT NOT NULL DEFAULT '',
        error       TEXT NOT NULL DEFAULT '',
        started_by  BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_eval_runs_item ON mindpool_eval_runs(kind, ref_id)",
    """CREATE TABLE IF NOT EXISTS mindpool_skill_submissions (
        id          TEXT PRIMARY KEY,
        ts          BIGINT NOT NULL,
        user_id     BIGINT NOT NULL,
        device_id   TEXT NOT NULL,
        name        TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        note        TEXT NOT NULL DEFAULT '',
        bundle      TEXT NOT NULL,
        size        BIGINT NOT NULL DEFAULT 0,
        status      TEXT NOT NULL DEFAULT 'pending',
        review_note TEXT NOT NULL DEFAULT '',
        reviewed_by BIGINT NOT NULL DEFAULT 0,
        reviewed_at BIGINT NOT NULL DEFAULT 0,
        package_id  TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_skill_sub_ts ON mindpool_skill_submissions(ts)",
)


class OpsSettings(BaseModel):
    require_eval: bool = Field(
        default=True, description="A pilot item becomes official only after its evaluation passes."
    )
    pass_percent: int = Field(default=80, ge=1, le=100, description="Share of cases to pass.")
    feedback_enabled: bool = Field(default=True, description="Employees may rate answers.")
    submissions_enabled: bool = Field(
        default=True, description="Employees may share skill packages for review."
    )


class OpsError(Exception):
    pass


def _rows(cur: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _words(items: list[str]) -> list[str]:
    return [w.strip()[:100] for w in items if w and w.strip()][:20]


def citations(text: str) -> list[str]:
    """Titles of company knowledge an answer marked as used, in order, once each."""
    out: list[str] = []
    for m in CITATION.finditer(text or ""):
        title = m.group(1).strip()
        if title and title not in out:
            out.append(title)
    return out


def grade(answer: str, must_include: list[str], must_not: list[str]) -> dict[str, Any]:
    low = (answer or "").lower()
    missing = [w for w in must_include if w.lower() not in low]
    found = [w for w in must_not if w.lower() in low]
    return {"passed": not missing and not found, "missing": missing, "forbidden": found}


def item_prompt(kind: str, meta: dict[str, Any], files: list[tuple[str, bytes]]) -> str:
    """System text of an expert or skill package for an evaluation run."""
    if kind == "expert":
        head = f"你是公司专家「{meta.get('name', '')}」。{meta.get('description', '')}"
    else:
        head = f"你可以使用技能包「{meta.get('name', '')}」里的技能。{meta.get('description', '')}"
    parts = [head]
    picked = sorted(
        (p, d)
        for p, d in files
        if p.lower().endswith(".md") and (p.count("/") == 0 or p.endswith("SKILL.md"))
    )
    used = len(head)
    for path, data in picked:
        text = data.decode("utf-8", "replace").strip()
        if not text:
            continue
        block = f"\n\n# {path}\n{text}"
        if used + len(block) > PROMPT_CAP:
            block = block[: max(0, PROMPT_CAP - used)]
        parts.append(block)
        used += len(block)
        if used >= PROMPT_CAP:
            break
    return "".join(parts)


async def ask_model(http: Any, provider: Any, model: str, system: str, question: str) -> str:
    """One plain chat completion at a server provider."""
    from .upstream import chat_endpoint

    url, headers = chat_endpoint(provider, model)
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": question},
        ],
        "temperature": 0.2,
    }
    resp = await http.post(url, json=body, headers=headers)
    if resp.status_code >= 400:
        raise RuntimeError(f"model returned HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    return str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")


class Ops:
    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._db = rt.server.services.db
        self._evals: set[tuple[str, str]] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        self._tasks.clear()

    # settings
    def settings(self) -> OpsSettings:
        body, _ = self.rt.store.get_policy(SETTINGS_NAME)
        return OpsSettings.model_validate(body) if body else OpsSettings()

    def save_settings(self, s: OpsSettings, user_id: int) -> None:
        self.rt.store.put_policy(s.model_dump(), user_id, name=SETTINGS_NAME)

    # ── feedback ──────────────────────────────────────────────────────────

    def add_feedback(
        self,
        *,
        user_id: int,
        device_id: str,
        thread_id: str,
        turn_at: int,
        rating: str,
        comment: str = "",
        question: str = "",
        answer: str = "",
        project_name: str = "",
        agent_name: str = "",
    ) -> dict[str, Any]:
        if not self.settings().feedback_enabled:
            raise OpsError("公司没有开放回答评价")
        if rating not in ("up", "down", "none"):
            raise OpsError("rating must be up, down or none")
        clean = self.rt.dlp.clean_text
        fields = {
            "question": clean(question[:MAX_TEXT]),
            "answer": clean(answer[:MAX_TEXT]),
            "comment": clean(comment[:MAX_COMMENT]),
            "project_name": project_name[:200],
            "agent_name": agent_name[:200],
        }
        key = (device_id, thread_id[:200], int(turn_at))
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT id, status FROM mindpool_feedback "
                "WHERE device_id = ? AND thread_id = ? AND turn_at = ?",
                key,
            ).fetchone()
            if rating == "none":
                if row is not None:
                    conn.execute("DELETE FROM mindpool_feedback WHERE id = ?", (dict(row)["id"],))
                return {"id": "", "rating": "none"}
            if row is None:
                fid = str(new_ulid())
                conn.execute(
                    "INSERT INTO mindpool_feedback(id, ts, user_id, device_id, project_name, "
                    "thread_id, turn_at, question, answer, agent_name, rating, comment) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        fid,
                        now(),
                        user_id,
                        *key[:1],
                        fields["project_name"],
                        *key[1:],
                        fields["question"],
                        fields["answer"],
                        fields["agent_name"],
                        rating,
                        fields["comment"],
                    ),
                )
            else:
                fid = dict(row)["id"]
                # Changing a rating opens it again: the company should look at it anew.
                conn.execute(
                    "UPDATE mindpool_feedback SET ts = ?, rating = ?, comment = ?, "
                    "question = ?, answer = ?, status = 'open' WHERE id = ?",
                    (
                        now(),
                        rating,
                        fields["comment"],
                        fields["question"],
                        fields["answer"],
                        fid,
                    ),
                )
        return {"id": fid, "rating": rating}

    def my_feedback(self, device_id: str, thread_ids: list[str]) -> list[dict[str, Any]]:
        if not thread_ids:
            return []
        marks = ",".join("?" for _ in thread_ids[:200])
        with self._db.connect() as conn:
            return _rows(
                conn.execute(
                    "SELECT thread_id, turn_at, rating, comment, status FROM mindpool_feedback "
                    f"WHERE device_id = ? AND thread_id IN ({marks})",
                    (device_id, *thread_ids[:200]),
                )
            )

    def feedback(
        self, status: str = "", rating: str = "", limit: int = 200
    ) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if status:
            where.append("status = ?")
            args.append(status)
        if rating:
            where.append("rating = ?")
            args.append(rating)
        sql = "SELECT * FROM mindpool_feedback"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY ts DESC LIMIT ?"
        with self._db.connect() as conn:
            rows = _rows(conn.execute(sql, (*args, max(1, min(limit, 1000)))))
        for r in rows:
            r["user_label"] = self.rt.user_label(int(r["user_id"]))
        return rows

    def handle_feedback(self, fid: str, status: str, note: str, by: int) -> bool:
        if status not in ("open", "handled"):
            raise OpsError("status must be open or handled")
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE mindpool_feedback SET status = ?, note = ?, handled_by = ?, handled_at = ? "
                "WHERE id = ?",
                (status, note[:MAX_COMMENT], by, now() if status == "handled" else 0, fid),
            )
            return bool(getattr(cur, "rowcount", 1))

    # ── catalog stages ────────────────────────────────────────────────────

    def stages(self) -> dict[tuple[str, str], dict[str, Any]]:
        with self._db.connect() as conn:
            rows = _rows(conn.execute("SELECT * FROM mindpool_catalog_stage"))
        out = {}
        for r in rows:
            r["pilot_group_ids"] = json.loads(r.get("pilot_group_ids") or "[]")
            out[(r["kind"], r["ref_id"])] = r
        return out

    def stage_of(self, kind: str, ref_id: str) -> dict[str, Any]:
        return self.stages().get((kind, ref_id), {"stage": "official", "pilot_group_ids": []})

    def visible(self, entry: dict[str, Any], groups: set[str]) -> bool:
        """Whether a catalog entry reaches a person in these groups, pilot stage included."""
        st = self.stage_of(entry["kind"], entry["ref_id"])
        if st["stage"] == "pilot":
            return bool(groups & set(st["pilot_group_ids"]))
        return not entry["group_ids"] or bool(groups & set(entry["group_ids"]))

    def set_stage(
        self, kind: str, ref_id: str, stage: str, pilot_group_ids: list[str], by: int
    ) -> dict[str, Any]:
        if stage not in ("pilot", "official"):
            raise OpsError("stage must be pilot or official")
        if stage == "pilot" and not pilot_group_ids:
            raise OpsError("试点至少选一个部门")
        if stage == "official":
            s = self.settings()
            if s.require_eval:
                last = self.last_eval(kind, ref_id)
                if last is None or last["status"] != "ok" or not last["total"]:
                    raise OpsError("还没有跑过评测，或最近一次评测没有完成")
                if last["passed"] * 100 < s.pass_percent * last["total"]:
                    raise OpsError(
                        f"最近一次评测通过 {last['passed']}/{last['total']}，"
                        f"低于公司要求的 {s.pass_percent}%"
                    )
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_catalog_stage WHERE kind = ? AND ref_id = ?", (kind, ref_id)
            )
            conn.execute(
                "INSERT INTO mindpool_catalog_stage(kind, ref_id, stage, pilot_group_ids, "
                "updated_at, updated_by) VALUES (?, ?, ?, ?, ?, ?)",
                (kind, ref_id, stage, json.dumps(pilot_group_ids[:200]), now(), by),
            )
        return self.stage_of(kind, ref_id)

    def forget_item(self, kind: str, ref_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_catalog_stage WHERE kind = ? AND ref_id = ?", (kind, ref_id)
            )

    # ── evaluation ────────────────────────────────────────────────────────

    def cases(self, kind: str, ref_id: str) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = _rows(
                conn.execute(
                    "SELECT * FROM mindpool_eval_cases WHERE kind = ? AND ref_id = ? "
                    "ORDER BY created_at, id",
                    (kind, ref_id),
                )
            )
        for r in rows:
            r["must_include"] = json.loads(r["must_include"] or "[]")
            r["must_not"] = json.loads(r["must_not"] or "[]")
        return rows

    def put_cases(
        self, kind: str, ref_id: str, cases: list[dict[str, Any]], by: int
    ) -> list[dict[str, Any]]:
        if len(cases) > MAX_CASES:
            raise OpsError(f"一个评测集最多 {MAX_CASES} 题")
        t = now()
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_eval_cases WHERE kind = ? AND ref_id = ?", (kind, ref_id)
            )
            for i, c in enumerate(cases):
                q = str(c.get("question") or "").strip()[:MAX_TEXT]
                if not q:
                    continue
                conn.execute(
                    "INSERT INTO mindpool_eval_cases(id, kind, ref_id, question, must_include, "
                    "must_not, created_at, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        str(new_ulid()),
                        kind,
                        ref_id,
                        q,
                        json.dumps(_words(list(c.get("must_include") or [])), ensure_ascii=False),
                        json.dumps(_words(list(c.get("must_not") or [])), ensure_ascii=False),
                        t + i,
                        by,
                    ),
                )
        return self.cases(kind, ref_id)

    def eval_runs(self, kind: str, ref_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = _rows(
                conn.execute(
                    "SELECT * FROM mindpool_eval_runs WHERE kind = ? AND ref_id = ? "
                    "ORDER BY started_at DESC, id DESC LIMIT ?",
                    (kind, ref_id, limit),
                )
            )
        for r in rows:
            r["results"] = json.loads(r["results"] or "[]")
        return rows

    def last_eval(self, kind: str, ref_id: str) -> dict[str, Any] | None:
        runs = [r for r in self.eval_runs(kind, ref_id, 5) if r["status"] != "running"]
        return runs[0] if runs else None

    def last_evals(self) -> dict[tuple[str, str], dict[str, Any]]:
        with self._db.connect() as conn:
            rows = _rows(
                conn.execute(
                    "SELECT kind, ref_id, status, passed, total, started_at, finished_at "
                    "FROM mindpool_eval_runs ORDER BY started_at DESC, id DESC"
                )
            )
        out: dict[tuple[str, str], dict[str, Any]] = {}
        for r in rows:
            out.setdefault((r["kind"], r["ref_id"]), r)
        return out

    def start_eval(self, kind: str, ref_id: str, by: int) -> str:
        from .. import catalog as company_catalog

        if (kind, ref_id) in self._evals:
            raise OpsError("这一项正在评测，请稍等")
        cases = self.cases(kind, ref_id)
        if not cases:
            raise OpsError("先写评测题")
        s = self.rt.analyzer.settings()
        provider = next((p for p in self.rt.provider_rows() if p.name == s.provider), None)
        if not s.model or provider is None or not provider.api_key:
            raise OpsError("评测用公司的分析模型，请先在“分析”里选好模型")
        meta, files = company_catalog.read_item(self.rt.server, kind, ref_id)
        system = item_prompt(kind, meta, files)
        rid = str(new_ulid())
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_eval_runs(id, kind, ref_id, started_at, total, model, "
                "started_by) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (rid, kind, ref_id, now(), len(cases), s.model, by),
            )
        self._evals.add((kind, ref_id))
        task = asyncio.create_task(
            self._run_eval(rid, kind, ref_id, cases, provider, s.model, system)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return rid

    async def _run_eval(
        self,
        rid: str,
        kind: str,
        ref_id: str,
        cases: list[dict[str, Any]],
        provider: Any,
        model: str,
        system: str,
    ) -> None:
        results: list[dict[str, Any]] = []
        status, error = "ok", ""
        try:
            for c in cases:
                try:
                    # These calls do not pass the gateway, so they are checked here.
                    answer = await ask_model(
                        self.rt.http(),
                        provider,
                        model,
                        system,
                        self.rt.dlp.clean_text(c["question"]),
                    )
                except Exception as exc:  # one case failing is a failed case, not a crash
                    results.append(
                        {
                            "case_id": c["id"],
                            "question": c["question"],
                            "passed": False,
                            "missing": [],
                            "forbidden": [],
                            "answer": "",
                            "error": str(exc)[:300],
                        }
                    )
                    continue
                g = grade(answer, c["must_include"], c["must_not"])
                results.append(
                    {"case_id": c["id"], "question": c["question"], **g, "answer": answer[:2000]}
                )
        except asyncio.CancelledError:
            status, error = "error", "服务器重启，评测中断"
            raise
        except Exception as exc:
            status, error = "error", str(exc)[:500]
        finally:
            self._evals.discard((kind, ref_id))
            with self._db.transaction() as conn:
                conn.execute(
                    "UPDATE mindpool_eval_runs SET finished_at = ?, status = ?, passed = ?, "
                    "results = ?, error = ? WHERE id = ?",
                    (
                        now(),
                        status,
                        sum(1 for r in results if r["passed"]),
                        json.dumps(results, ensure_ascii=False),
                        error,
                        rid,
                    ),
                )

    def evaluating(self, kind: str, ref_id: str) -> bool:
        return (kind, ref_id) in self._evals

    # ── skill submissions ─────────────────────────────────────────────────

    def submit_skill(
        self, user_id: int, device_id: str, bundle: dict[str, Any], note: str
    ) -> dict[str, Any]:
        from .. import catalog as company_catalog

        if not self.settings().submissions_enabled:
            raise OpsError("公司没有开放技能分享")
        files = company_catalog.decode_files(bundle)
        size = sum(len(d) for _, d in files)
        if not files:
            raise OpsError("技能包里没有文件")
        if size > MAX_SUBMISSION_BYTES:
            raise OpsError(f"技能包超过 {MAX_SUBMISSION_BYTES // 1024 // 1024} MB")
        meta = bundle.get("meta") or {}
        clean: dict[str, Any] = {
            "kind": "skill_package",
            "meta": {
                "name": str(meta.get("name") or "")[:100] or "未命名技能包",
                "description": str(meta.get("description") or "")[:1000],
                "icon_name": str(meta.get("icon_name") or "")[:100],
            },
            "files": [{"path": p, "data": base64.b64encode(d).decode("ascii")} for p, d in files],
        }
        sid = str(new_ulid())
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_skill_submissions(id, ts, user_id, device_id, name, "
                "description, note, bundle, size) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sid,
                    now(),
                    user_id,
                    device_id,
                    clean["meta"]["name"],
                    clean["meta"]["description"],
                    note[:MAX_COMMENT],
                    json.dumps(clean, ensure_ascii=False),
                    size,
                ),
            )
        self.rt.alerts.notify(
            f"skill-sub-{sid}",
            f"{self.rt.user_label(user_id)} 分享了技能包「{clean['meta']['name']}」，等待审核",
            scope="catalog",
        )
        return {"id": sid, "status": "pending"}

    _LIST = (
        "id, ts, user_id, device_id, name, description, note, size, status, review_note, "
        "reviewed_by, reviewed_at, package_id"
    )

    def submissions(self, status: str = "", user_id: int | None = None) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if status:
            where.append("status = ?")
            args.append(status)
        if user_id is not None:
            where.append("user_id = ?")
            args.append(user_id)
        sql = f"SELECT {self._LIST} FROM mindpool_skill_submissions"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY ts DESC LIMIT 500"
        with self._db.connect() as conn:
            rows = _rows(conn.execute(sql, tuple(args)))
        for r in rows:
            r["user_label"] = self.rt.user_label(int(r["user_id"]))
        return rows

    def submission(self, sid: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM mindpool_skill_submissions WHERE id = ?", (sid,)
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        bundle = json.loads(d.pop("bundle") or "{}")
        files = []
        for f in bundle.get("files") or []:
            data = base64.b64decode(f.get("data") or "")
            text = ""
            if f["path"].lower().endswith((".md", ".txt", ".py", ".json", ".yaml", ".yml", ".sh")):
                text = data.decode("utf-8", "replace")[:20000]
            files.append({"path": f["path"], "size": len(data), "text": text})
        d["files"] = files
        d["user_label"] = self.rt.user_label(int(d["user_id"]))
        d["bundle"] = bundle
        return d

    def approve(
        self,
        sid: str,
        by: int,
        *,
        group_ids: list[str],
        required: bool,
        note: str,
        stage: str,
    ) -> dict[str, Any]:
        from .. import catalog as company_catalog

        sub = self.submission(sid)
        if sub is None:
            raise OpsError("找不到这条分享")
        if sub["status"] != "pending":
            raise OpsError("这条分享已经审过了")
        bundle = sub["bundle"]
        bundle["meta"]["description"] = (
            bundle["meta"].get("description") or ""
        ) or f"{sub['user_label']} 分享"
        package_id = company_catalog.install_package(self.rt.server, bundle, None)
        self.rt.store.put_catalog("skill_package", package_id, required, note, by, group_ids)
        if stage == "pilot":
            with self._db.transaction() as conn:
                conn.execute(
                    "DELETE FROM mindpool_catalog_stage WHERE kind = ? AND ref_id = ?",
                    ("skill_package", package_id),
                )
                conn.execute(
                    "INSERT INTO mindpool_catalog_stage(kind, ref_id, stage, pilot_group_ids, "
                    "updated_at, updated_by) VALUES ('skill_package', ?, 'pilot', ?, ?, ?)",
                    (package_id, json.dumps(group_ids), now(), by),
                )
        self._review(sid, "approved", note, by, package_id)
        return {"id": sid, "status": "approved", "package_id": package_id}

    def reject(self, sid: str, by: int, note: str) -> dict[str, Any]:
        sub = self.submission(sid)
        if sub is None:
            raise OpsError("找不到这条分享")
        if sub["status"] != "pending":
            raise OpsError("这条分享已经审过了")
        self._review(sid, "rejected", note, by, "")
        return {"id": sid, "status": "rejected"}

    def _review(self, sid: str, status: str, note: str, by: int, package_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE mindpool_skill_submissions SET status = ?, review_note = ?, "
                "reviewed_by = ?, reviewed_at = ?, package_id = ? WHERE id = ?",
                (status, note[:MAX_COMMENT], by, now(), package_id, sid),
            )

    # ── overview ──────────────────────────────────────────────────────────

    def overview(self, days: int = 30) -> dict[str, Any]:
        days = max(1, min(days, 180))
        tz = self.rt.local_midnight().tzinfo
        end = self.rt.local_midnight() + timedelta(days=1)
        start = end - timedelta(days=days)
        since = int(start.timestamp())
        day_keys = [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]

        def day(ts: int) -> str:
            return datetime.fromtimestamp(int(ts), tz).strftime("%Y-%m-%d")

        with self._db.connect() as conn:
            usage = _rows(
                conn.execute(
                    "SELECT ts, user_id, total_tokens, department_id FROM mindpool_gateway_usage "
                    "WHERE ts >= ? AND status = 'ok'",
                    (since,),
                )
            )
            records = _rows(
                conn.execute(
                    "SELECT ts, user_id, body FROM mindpool_records WHERE ts >= ?", (since,)
                )
            )
            feedback = _rows(
                conn.execute(
                    "SELECT ts, rating, status FROM mindpool_feedback WHERE ts >= ?", (since,)
                )
            )
            devices = _rows(
                conn.execute("SELECT user_id, status FROM mindpool_devices WHERE status = 'active'")
            )
        per_day: dict[str, dict[str, Any]] = {
            k: {"day": k, "people": set(), "calls": 0, "tokens": 0, "turns": 0, "cited": 0}
            for k in day_keys
        }
        by_dept: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"people": set(), "calls": 0, "tokens": 0}
        )
        for u in usage:
            d = per_day.get(day(u["ts"]))
            if d is None:
                continue
            d["people"].add(int(u["user_id"]))
            d["calls"] += 1
            d["tokens"] += int(u["total_tokens"] or 0)
            dept = by_dept[str(u.get("department_id") or "")]
            dept["people"].add(int(u["user_id"]))
            dept["calls"] += 1
            dept["tokens"] += int(u["total_tokens"] or 0)
        cited_titles: dict[str, int] = defaultdict(int)
        for r in records:
            d = per_day.get(day(r["ts"]))
            if d is None:
                continue
            d["turns"] += 1
            d["people"].add(int(r["user_id"]))
            try:
                answer = str(blobstore.body_of(r["body"]).get("answer") or "")
            except ValueError:
                answer = ""
            found = citations(answer)
            if found:
                d["cited"] += 1
                for t in found:
                    cited_titles[t] += 1
        last7 = set(day_keys[-7:])
        week_people: set[int] = set()
        for k in last7:
            week_people |= per_day[k]["people"]
        names = {d.group_id: d.name for d in self.rt.departments.all()}
        up = sum(1 for f in feedback if f["rating"] == "up")
        down = sum(1 for f in feedback if f["rating"] == "down")
        stages = self.stages()
        catalog = self.rt.store.catalog()
        return {
            "days": [{**d, "people": len(d["people"])} for d in (per_day[k] for k in day_keys)],
            "enrolled_people": len({int(d["user_id"]) for d in devices}),
            "active_today": len(per_day[day_keys[-1]]["people"]),
            "active_week": len(week_people),
            "turns": sum(per_day[k]["turns"] for k in day_keys),
            "tokens": sum(per_day[k]["tokens"] for k in day_keys),
            "cited_turns": sum(per_day[k]["cited"] for k in day_keys),
            "top_cited": [
                {"title": t, "count": n}
                for t, n in sorted(cited_titles.items(), key=lambda kv: -kv[1])[:10]
            ],
            "feedback": {
                "up": up,
                "down": down,
                "open": sum(1 for f in feedback if f["status"] == "open" and f["rating"] == "down"),
            },
            "departments": sorted(
                (
                    {
                        "group_id": g,
                        "name": names.get(g, "") if g else "",
                        "people": len(v["people"]),
                        "calls": v["calls"],
                        "tokens": v["tokens"],
                    }
                    for g, v in by_dept.items()
                ),
                key=lambda x: -x["tokens"],
            )[:20],
            "knowledge_adopted": len(
                self.rt.analyzer.store.knowledge(status="approved", limit=5000)
            ),
            "catalog": {
                "items": len(catalog),
                "pilot": sum(
                    1
                    for e in catalog
                    if stages.get((e["kind"], e["ref_id"]), {}).get("stage") == "pilot"
                ),
            },
            "submissions_pending": len(self.submissions("pending")),
        }

    def cite_known(self, titles: list[str]) -> list[dict[str, Any]]:
        """Citations with the adopted item they name, where one matches."""
        if not titles:
            return []
        items = self.rt.analyzer.store.knowledge(status="approved", limit=5000)
        by_title = {str(i["title"]).strip(): i for i in items}
        return [{"title": t, "id": (by_title.get(t) or {}).get("id", "")} for t in titles]
