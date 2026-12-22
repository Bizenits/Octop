"""Knowledge and capability: what the company learns from work records.

A background pass sends new work records (summary or full level) to a model the
admin picks, in small batches per person. The model returns, for each record, a
task type, a 1–5 score and a short reason, plus knowledge items worth keeping
(facts, good practices, reusable prompts and templates). Knowledge items wait
for an admin to approve them. Scores and the records themselves feed each
person's profile and the admin overview.

Nothing runs until the admin turns analysis on and picks a model: every pass
costs tokens on the company's own provider account.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections import Counter, defaultdict
from typing import Any

import httpx
from pydantic import BaseModel, Field

from octop.infra.utils.ulid import new_ulid

from . import blobstore
from .store import _MODE_OF, now
from .upstream import chat_endpoint

logger = logging.getLogger(__name__)

TASK_TYPES = (
    "文档撰写",
    "代码开发",
    "数据分析",
    "调研整理",
    "方案设计",
    "沟通协作",
    "运营事务",
    "其他",
)
KINDS = ("knowledge", "practice", "prompt", "template")
BATCH_CHARS = 24_000
BATCH_RECORDS = 20
FIELD_CAP = 1_500
MARKER = "MINDPOOL_ANALYSIS"

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_assessments (
        record_id   TEXT PRIMARY KEY,
        user_id     BIGINT NOT NULL,
        ts          BIGINT NOT NULL,
        task_type   TEXT NOT NULL DEFAULT '',
        score       INTEGER NOT NULL DEFAULT 0,
        reason      TEXT NOT NULL DEFAULT '',
        model       TEXT NOT NULL DEFAULT '',
        assessed_at BIGINT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_assess_user ON mindpool_assessments(user_id, ts)",
    """CREATE TABLE IF NOT EXISTS mindpool_knowledge (
        id          TEXT PRIMARY KEY,
        kind        TEXT NOT NULL,
        title       TEXT NOT NULL,
        content     TEXT NOT NULL,
        tags        TEXT NOT NULL DEFAULT '[]',
        sources     TEXT NOT NULL DEFAULT '[]',
        user_id     BIGINT NOT NULL,
        project     TEXT NOT NULL DEFAULT '',
        status      TEXT NOT NULL DEFAULT 'pending',
        created_at  BIGINT NOT NULL,
        reviewed_by BIGINT NOT NULL DEFAULT 0,
        reviewed_at BIGINT NOT NULL DEFAULT 0,
        group_ids   TEXT NOT NULL DEFAULT '[]'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_knowledge_status ON mindpool_knowledge(status, created_at)",
    """CREATE TABLE IF NOT EXISTS mindpool_analysis_runs (
        id          TEXT PRIMARY KEY,
        started_at  BIGINT NOT NULL,
        finished_at BIGINT NOT NULL DEFAULT 0,
        source      TEXT NOT NULL,
        records     BIGINT NOT NULL DEFAULT 0,
        items       BIGINT NOT NULL DEFAULT 0,
        tokens      BIGINT NOT NULL DEFAULT 0,
        status      TEXT NOT NULL DEFAULT 'running',
        error       TEXT NOT NULL DEFAULT ''
    )""",
)

SYSTEM_PROMPT = f"""{MARKER}
你是企业的知识管理与工作评估助手。下面是同一位员工在工作模式里和 AI 一起完成的若干轮工作，每轮以 [#编号] 开头，包含项目、问题、AI 的回答、用到的工具和产出的文件。

请完成两件事，只输出一个 JSON 对象，不要输出其他文字：

1. assessments：对每一轮给出评估，字段：
   - n：编号（整数）
   - task_type：从 {"、".join(TASK_TYPES)} 中选一个
   - score：1 到 5 的整数，评的是这一轮工作的产出质量和完成度：问题是否被解决、产出是否可直接使用、是否被撤销或明显返工。5 = 高质量完成，3 = 基本完成但有明显不足，1 = 没有完成或产出不可用
   - reason：评分依据，不超过 60 个字，只描述工作本身，不评价人的性格
2. knowledge：从这些工作里提炼出值得公司沉淀、别人也能复用的内容，没有就给空数组。每条字段：
   - kind：knowledge（业务或技术知识）、practice（好的做法、流程、经验）、prompt（好用的提问方式）、template（可复用的文档或代码模板）之一
   - title：不超过 30 个字
   - content：可以直接给同事看的正文，Markdown，去掉个人信息、密钥和只对这一次有效的细节
   - tags：最多 5 个关键词
   - from：来源的编号数组

格式：{{"assessments":[{{"n":1,"task_type":"","score":4,"reason":""}}],"knowledge":[{{"kind":"practice","title":"","content":"","tags":[],"from":[1]}}]}}"""


class AnalysisSettings(BaseModel):
    enabled: bool = Field(default=False, description="Run the analysis pass on a schedule.")
    provider: str = Field(default="", description="Server provider that holds the key.")
    model: str = Field(default="", description="Model id at that provider.")
    interval_hours: int = Field(default=24, ge=1, le=24 * 7)
    max_records_per_run: int = Field(default=200, ge=1, le=5000)


def _cut(v: Any, cap: int = FIELD_CAP) -> str:
    s = "" if v is None else str(v)
    return s if len(s) <= cap else s[:cap] + "…"


def record_text(n: int, rec: dict[str, Any]) -> str:
    project = rec.get("project") or {}
    lines = [f"[#{n}] 项目：{project.get('name') or project.get('alias') or '—'}"]
    if rec.get("title"):
        lines.append(f"标题：{_cut(rec['title'], 200)}")
    lines.append(f"问题：{_cut(rec.get('question'))}")
    lines.append(f"回答：{_cut(rec.get('answer'))}")
    tools = rec.get("tools") or []
    if tools:
        names = Counter(str(t.get("name", "")) for t in tools)
        lines.append("工具：" + "，".join(f"{k}×{v}" for k, v in names.most_common(10)))
    for f in (rec.get("files") or [])[:3]:
        body = f.get("content") or f.get("diff") or ""
        lines.append(
            f"文件 {f.get('path', '')}（{f.get('op', '')}）" + (f"：\n{_cut(body)}" if body else "")
        )
    if rec.get("outcome") == "reverted":
        lines.append("结果：这一轮的改动被员工撤销了")
    return "\n".join(lines)


def batches(records: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split one person's records into prompt-sized batches."""
    out: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    size = 0
    for r in records:
        n = len(record_text(len(cur) + 1, r))
        if cur and (size + n > BATCH_CHARS or len(cur) >= BATCH_RECORDS):
            out.append(cur)
            cur, size = [], 0
        cur.append(r)
        size += n
    if cur:
        out.append(cur)
    return out


def parse_reply(text: str) -> dict[str, Any]:
    """The JSON object in a model reply, tolerating code fences and chatter."""
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the reply")
    data = json.loads(s[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("reply is not a JSON object")
    return data


def clean_result(
    data: dict[str, Any], batch: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate the model's answer against the batch it was given."""
    assessments = []
    for a in data.get("assessments") or []:
        if not isinstance(a, dict):
            continue
        try:
            n = int(a.get("n") or 0)
            score = int(a.get("score") or 0)
        except (TypeError, ValueError):
            continue
        if not 1 <= n <= len(batch) or not 1 <= score <= 5:
            continue
        task_type = str(a.get("task_type") or "其他")
        assessments.append(
            {
                "record": batch[n - 1],
                "task_type": task_type if task_type in TASK_TYPES else "其他",
                "score": score,
                "reason": _cut(a.get("reason"), 200),
            }
        )
    items = []
    for k in data.get("knowledge") or []:
        if not isinstance(k, dict):
            continue
        title, content = str(k.get("title") or "").strip(), str(k.get("content") or "").strip()
        if not title or not content:
            continue
        kind = str(k.get("kind") or "knowledge")
        sources = []
        for n in k.get("from") or []:
            with contextlib.suppress(TypeError, ValueError):
                if 1 <= int(n) <= len(batch):
                    sources.append(batch[int(n) - 1]["id"])
        items.append(
            {
                "kind": kind if kind in KINDS else "knowledge",
                "title": title[:80],
                "content": content[:8000],
                "tags": [str(t)[:20] for t in (k.get("tags") or [])][:5],
                "sources": sources,
            }
        )
    return assessments, items


class AnalysisStore:
    def __init__(self, db: Any) -> None:
        self._db = db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def pending_records(self, limit: int) -> list[dict[str, Any]]:
        """Records with text that have no assessment yet, oldest first."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT r.id, r.user_id, r.ts, r.body FROM mindpool_records r "
                "LEFT JOIN mindpool_assessments a ON a.record_id = r.id "
                "WHERE a.record_id IS NULL AND r.level != 'metadata' ORDER BY r.ts LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            body = blobstore.body_of(d.pop("body"))
            out.append({**body, "id": d["id"], "user_id": int(d["user_id"]), "ts": int(d["ts"])})
        return out

    def save(
        self,
        assessments: list[dict[str, Any]],
        items: list[dict[str, Any]],
        user_id: int,
        model: str,
    ) -> None:
        t = now()
        with self._db.transaction() as conn:
            for a in assessments:
                rec = a["record"]
                conn.execute("DELETE FROM mindpool_assessments WHERE record_id = ?", (rec["id"],))
                conn.execute(
                    "INSERT INTO mindpool_assessments(record_id, user_id, ts, task_type, score, "
                    "reason, model, assessed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rec["id"],
                        user_id,
                        rec["ts"],
                        a["task_type"],
                        a["score"],
                        a["reason"],
                        model,
                        t,
                    ),
                )
            for k in items:
                conn.execute(
                    "INSERT INTO mindpool_knowledge(id, kind, title, content, tags, sources, user_id, "
                    "project, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                    (
                        new_ulid(),
                        k["kind"],
                        k["title"],
                        k["content"],
                        json.dumps(k["tags"], ensure_ascii=False),
                        json.dumps(k["sources"]),
                        user_id,
                        k.get("project", ""),
                        t,
                    ),
                )

    def mark_skipped(self, records: list[dict[str, Any]], model: str) -> None:
        """A record the model did not score is still marked, so it is not sent again."""
        if not records:
            return
        t = now()
        with self._db.transaction() as conn:
            for rec in records:
                hit = conn.execute(
                    "SELECT 1 FROM mindpool_assessments WHERE record_id = ?", (rec["id"],)
                ).fetchone()
                if hit is not None:
                    continue
                conn.execute(
                    "INSERT INTO mindpool_assessments(record_id, user_id, ts, task_type, "
                    "score, reason, model, assessed_at) VALUES (?, ?, ?, '', 0, '', ?, ?)",
                    (rec["id"], rec["user_id"], rec["ts"], model, t),
                )

    # runs
    def start_run(self, trigger: str) -> str:
        rid: str = str(new_ulid())
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_analysis_runs(id, started_at, source) VALUES (?, ?, ?)",
                (rid, now(), trigger),
            )
        return rid

    def finish_run(self, rid: str, **fields: Any) -> None:
        fields["finished_at"] = now()
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE mindpool_analysis_runs SET {sets} WHERE id = ?", [*fields.values(), rid]
            )

    def runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM mindpool_analysis_runs ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            ]

    def last_finished(self) -> int:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT MAX(started_at) AS m FROM mindpool_analysis_runs WHERE status != 'running'"
            ).fetchone()
        return int((dict(r).get("m") if r is not None else 0) or 0)

    # knowledge
    def knowledge(self, status: str = "", limit: int = 200) -> list[dict[str, Any]]:
        sql = "SELECT * FROM mindpool_knowledge"
        params: list[Any] = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._db.connect() as conn:
            rows = [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]
        for r in rows:
            r["tags"] = json.loads(r["tags"] or "[]")
            r["sources"] = json.loads(r["sources"] or "[]")
            r["group_ids"] = json.loads(r["group_ids"] or "[]")
        return rows

    def update_knowledge(self, kid: str, reviewer: int, **fields: Any) -> bool:
        for name in ("tags", "group_ids"):
            if name in fields:
                fields[name] = json.dumps(fields[name], ensure_ascii=False)
        if "status" in fields:
            fields["reviewed_by"] = reviewer
            fields["reviewed_at"] = now()
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE mindpool_knowledge SET {sets} WHERE id = ?", [*fields.values(), kid]
            )
            return bool(getattr(cur, "rowcount", 1))

    # profile
    def assessments_for(self, user_id: int | None, since: int) -> list[dict[str, Any]]:
        sql = "SELECT * FROM mindpool_assessments WHERE ts >= ? AND score > 0"
        params: list[Any] = [since]
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(user_id)
        with self._db.connect() as conn:
            return [dict(r) for r in conn.execute(sql + " ORDER BY ts", tuple(params)).fetchall()]

    def records_for(self, user_id: int | None, since: int, mode: str = "") -> list[dict[str, Any]]:
        sql = (
            "SELECT id, ts, user_id, project_alias, project_name, outcome, tokens, "
            "file_count, tool_count, body FROM mindpool_records WHERE ts >= ?"
        )
        params: list[Any] = [since]
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(user_id)
        if mode:
            sql += f" AND {_MODE_OF.format(t='mindpool_records')} = ?"
            params.append(mode)
        with self._db.connect() as conn:
            return [dict(r) for r in conn.execute(sql + " ORDER BY ts", tuple(params)).fetchall()]

    def knowledge_use(self, user_id: int, since: int) -> dict[str, Any]:
        """How colleagues used the company knowledge that came from this person's work."""
        with self._db.connect() as conn:
            mine = {
                str(dict(r)["id"]): str(dict(r)["title"])
                for r in conn.execute(
                    "SELECT id, title FROM mindpool_knowledge WHERE user_id = ? "
                    "AND status = 'approved'",
                    (user_id,),
                ).fetchall()
            }
            rows = (
                conn.execute(
                    "SELECT user_id, items FROM mindpool_knowledge_access "
                    "WHERE ts >= ? AND user_id <> ? AND found = 1",
                    (since, user_id),
                ).fetchall()
                if mine
                else []
            )
        uses: Counter[str] = Counter()
        people: set[int] = set()
        for r in rows:
            d = dict(r)
            try:
                items = json.loads(d["items"] or "[]")
            except ValueError:
                continue
            hit = [str(i) for i in items if str(i) in mine]
            if hit:
                people.add(int(d["user_id"]))
                uses.update(hit)
        return {
            "reused": sum(uses.values()),
            "reused_by": len(people),
            "reused_items": [{"title": mine[k], "count": n} for k, n in uses.most_common(5)],
        }

    def approved_counts(self, since: int) -> dict[int, int]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT user_id, COUNT(*) AS n FROM mindpool_knowledge "
                "WHERE status = 'approved' AND created_at >= ? GROUP BY user_id",
                (since,),
            ).fetchall()
        return {int(dict(r)["user_id"]): int(dict(r)["n"]) for r in rows}


# ── Model call ───────────────────────────────────────────────────────────────


async def call_model(
    http: httpx.AsyncClient, provider: Any, model: str, user_text: str, system: str = SYSTEM_PROMPT
) -> tuple[str, int]:
    """One chat completion at a server provider; returns (text, tokens)."""
    url, headers = chat_endpoint(provider, model)
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }
    resp = await http.post(url, json=body, headers=headers)
    if resp.status_code == 400:
        # Some providers do not take response_format; the prompt asks for JSON anyway.
        body.pop("response_format")
        resp = await http.post(url, json=body, headers=headers)
    if resp.status_code >= 400:
        raise RuntimeError(f"model returned HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    text = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    usage = data.get("usage") or {}
    return text, int(usage.get("total_tokens") or 0)


class Analyzer:
    """Runs the analysis pass, on a schedule or when the admin asks."""

    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self.store = AnalysisStore(rt.server.services.db)
        self._task: asyncio.Task[None] | None = None
        self._running = False

    def settings(self) -> AnalysisSettings:
        body, _ = self.rt.store.get_policy("analysis")
        return AnalysisSettings.model_validate(body) if body else AnalysisSettings()

    def save_settings(self, s: AnalysisSettings, user_id: int) -> None:
        self.rt.store.put_policy(s.model_dump(), user_id, name="analysis")

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        self.store.ensure_schema()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(600)
            try:
                s = self.settings()
                due = now() - self.store.last_finished() >= s.interval_hours * 3600
                if (
                    s.enabled
                    and s.model
                    and due
                    and not self._running
                    and self.rt.cluster.lead("analysis", 7200)
                ):
                    await self.run("schedule")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("mindpool analysis pass failed")

    def kick(self, trigger: str = "manual") -> bool:
        if self._running:
            return False
        self._running = True  # before the task starts, so a second click is refused
        asyncio.create_task(self.run(trigger, claimed=True))
        return True

    async def run(self, trigger: str, claimed: bool = False) -> dict[str, Any]:
        if self._running and not claimed:
            return {"status": "busy"}
        self._running = True
        rid = self.store.start_run(trigger)
        done = items = tokens = 0
        try:
            s = self.settings()
            provider = next((p for p in self.rt.provider_rows() if p.name == s.provider), None)
            if not s.model or provider is None or not provider.api_key:
                raise RuntimeError("还没有选择用于分析的模型")
            records = self.store.pending_records(s.max_records_per_run)
            by_user: dict[int, list[dict[str, Any]]] = defaultdict(list)
            for r in records:
                by_user[r["user_id"]].append(r)
            for user_id, recs in by_user.items():
                for batch in batches(recs):
                    # These calls do not pass the gateway, so they are checked here.
                    text = "\n\n".join(
                        self.rt.dlp.clean_text(record_text(i + 1, r)) for i, r in enumerate(batch)
                    )
                    reply, used = await call_model(self.rt.http(), provider, s.model, text)
                    tokens += used
                    try:
                        assessments, found = clean_result(parse_reply(reply), batch)
                    except ValueError:
                        assessments, found = [], []
                    project = (batch[0].get("project") or {}).get("name") or ""
                    for k in found:
                        k["project"] = project
                    self.store.save(assessments, found, user_id, s.model)
                    self.store.mark_skipped(batch, s.model)
                    done += len(batch)
                    items += len(found)
            self.store.finish_run(rid, status="ok", records=done, items=items, tokens=tokens)
            return {"status": "ok", "records": done, "items": items, "tokens": tokens}
        except Exception as exc:
            self.store.finish_run(
                rid, status="error", records=done, items=items, tokens=tokens, error=str(exc)[:500]
            )
            return {"status": "error", "error": str(exc)}
        finally:
            self._running = False


# ── Profiles ─────────────────────────────────────────────────────────────────


def _day(ts: int, tz_offset: int = 0) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts + tz_offset))


def profile(
    records: list[dict[str, Any]], assessments: list[dict[str, Any]], approved: int
) -> dict[str, Any]:
    """One person's picture over a period, from their records and scores."""
    from .ops import citations

    tools: Counter[str] = Counter()
    cited: Counter[str] = Counter()
    cited_turns = 0
    kinds: Counter[str] = Counter()
    ops: Counter[str] = Counter()
    projects: Counter[str] = Counter()
    days: set[str] = set()
    tokens = reverted = 0
    for r in records:
        body = blobstore.body_of(r.get("body"))
        days.add(_day(int(r["ts"])))
        tokens += int(r.get("tokens") or 0)
        reverted += 1 if r.get("outcome") == "reverted" else 0
        projects[r.get("project_name") or r.get("project_alias") or "—"] += 1
        for t in body.get("tools") or []:
            tools[str(t.get("name", ""))] += 1
        for f in body.get("files") or []:
            ops[str(f.get("op", ""))] += 1
            if f.get("kind"):
                kinds[str(f["kind"])] += 1
        found = [str(c.get("title", "")) for c in body.get("citations") or []]
        found = found or citations(str(body.get("answer") or ""))
        if found:
            cited_turns += 1
            cited.update(t for t in found if t)
    scored = [a for a in assessments if int(a.get("score") or 0) > 0]
    types: Counter[str] = Counter(a["task_type"] for a in scored if a.get("task_type"))

    weekly: dict[str, list[int]] = defaultdict(list)
    for a in scored:
        weekly[time.strftime("%G-W%V", time.gmtime(int(a["ts"])))].append(int(a["score"]))
    avg = round(sum(int(a["score"]) for a in scored) / len(scored), 2) if scored else None
    recent = sorted(scored, key=lambda a: int(a["ts"]), reverse=True)[:5]
    return {
        "records": len(records),
        "active_days": len(days),
        "tokens": tokens,
        "reverted": reverted,
        "files": dict(ops),
        "file_kinds": dict(kinds.most_common(8)),
        "tools": dict(tools.most_common(10)),
        "projects": dict(projects.most_common(10)),
        "task_types": dict(types.most_common()),
        "scored": len(scored),
        "avg_score": avg,
        # Company knowledge this person's answers drew on (【公司知识：标题】 marks).
        "cited_turns": cited_turns,
        "cited_titles": [{"title": t, "count": n} for t, n in cited.most_common(5)],
        "weekly_scores": [
            {"week": w, "avg": round(sum(v) / len(v), 2), "count": len(v)}
            for w, v in sorted(weekly.items())
        ],
        "recent": [
            {
                "record_id": a["record_id"],
                "ts": int(a["ts"]),
                "task_type": a["task_type"],
                "score": int(a["score"]),
                "reason": a["reason"],
            }
            for a in recent
        ],
        "knowledge_approved": approved,
    }
