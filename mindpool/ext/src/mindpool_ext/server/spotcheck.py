"""Monthly spot check: a random sample of work records for an auditor to look at.

On the first days of a month the server draws last month's sample by itself.
The auditor opens each record (logged like any other view), marks it, and
downloads the report. Only references are stored here; a record that was
deleted meanwhile shows as gone.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from octop.infra.utils.ulid import new_ulid

from .store import now

logger = logging.getLogger(__name__)

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_spot_checks (
        id         TEXT PRIMARY KEY,
        month      TEXT NOT NULL UNIQUE,
        created_at BIGINT NOT NULL,
        created_by BIGINT NOT NULL,
        totals     TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_spot_check_items (
        id          TEXT PRIMARY KEY,
        check_id    TEXT NOT NULL,
        record_id   TEXT NOT NULL,
        user_id     BIGINT NOT NULL,
        record_ts   BIGINT NOT NULL,
        result      TEXT NOT NULL DEFAULT '',
        note        TEXT NOT NULL DEFAULT '',
        reviewed_by BIGINT NOT NULL DEFAULT 0,
        reviewed_at BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_spot_items ON mindpool_spot_check_items(check_id)",
)


class SpotCheckSettings(BaseModel):
    enabled: bool = Field(default=True, description="Draw last month's sample automatically.")
    sample: int = Field(default=20, ge=1, le=500, description="Records per month.")
    per_person: int = Field(default=3, ge=1, le=50, description="At most this many of one person.")


class SpotCheckError(Exception):
    pass


def draw(
    records: list[tuple[str, int, int]], sample: int, per_person: int, rng: random.Random
) -> list[tuple[str, int, int]]:
    """A random sample of ``(record id, user id, ts)``, no more than ``per_person`` each."""
    order = rng.sample(records, len(records))
    taken: dict[int, int] = {}
    out: list[tuple[str, int, int]] = []
    for r in order:
        if len(out) == sample:
            break
        if taken.get(r[1], 0) < per_person:
            taken[r[1]] = taken.get(r[1], 0) + 1
            out.append(r)
    return sorted(out, key=lambda r: r[2])


class SpotChecks:
    def __init__(self, rt: Any) -> None:
        self._rt = rt
        self._db = rt.server.services.db
        self._task: asyncio.Task[None] | None = None

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(3600)
            try:
                if self._rt.cluster.lead("spot-checks", 3000):
                    await asyncio.to_thread(self.draw_last_month)
            except Exception:
                logger.exception("mindpool spot check: could not draw last month's sample")

    def settings(self) -> SpotCheckSettings:
        body, _ = self._rt.store.get_policy("spotcheck")
        return SpotCheckSettings.model_validate(body) if body else SpotCheckSettings()

    # drawing
    def _month(self, month: str) -> tuple[int, int]:
        """Start and end of ``YYYY-MM`` in the server's time zone."""
        tz = self._rt.local_midnight().tzinfo
        try:
            start = datetime.strptime(month, "%Y-%m").replace(tzinfo=tz)
        except ValueError:
            raise SpotCheckError("月份格式是 2026-12 这样") from None
        end = start.replace(year=start.year + start.month // 12, month=start.month % 12 + 1)
        return int(start.timestamp()), int(end.timestamp())

    def _last_month(self) -> str:
        first = self._rt.local_midnight().replace(day=1)
        return f"{first.year - (first.month == 1)}-{(first.month - 2) % 12 + 1:02d}"

    def _existing(self, month: str) -> tuple[dict[str, Any] | None, int]:
        """The month's check and how many of its records were looked at."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM mindpool_spot_checks WHERE month = ?", (month,)
            ).fetchone()
            if row is None:
                return None, 0
            n = conn.execute(
                "SELECT COUNT(*) AS n FROM mindpool_spot_check_items "
                "WHERE check_id = ? AND result <> ''",
                (dict(row)["id"],),
            ).fetchone()
        return dict(row), int(dict(n)["n"])

    def draw_last_month(self) -> str | None:
        if not self.settings().enabled:
            return None
        month = self._last_month()
        found, reviewed = self._existing(month)
        _, end = self._month(month)
        if found is not None and (int(found["created_at"]) >= end or reviewed):
            return None
        return self.create(month, 0)

    def create(self, month: str, user_id: int) -> str:
        """Draw a month's sample, replacing one nobody has started on."""
        start, end = self._month(month)
        if start > now():
            raise SpotCheckError("这个月还没到")
        found, reviewed = self._existing(month)
        if reviewed:
            raise SpotCheckError("这个月的抽检已经开始看了，不能重新抽")
        s = self.settings()
        with self._db.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, user_id, ts FROM mindpool_records WHERE ts >= ? AND ts < ? "
                    "AND user_id <> 0 AND device_id NOT IN "
                    "(SELECT device_id FROM mindpool_devices WHERE mode = 'personal')",
                    (start, end),
                ).fetchall()
            ]
        records = [(str(r["id"]), int(r["user_id"]), int(r["ts"])) for r in rows]
        picked = draw(records, s.sample, s.per_person, random.SystemRandom())
        totals = {
            "records": len(records),
            "people": len({r[1] for r in records}),
            "dlp": self._rt.dlp.counts(start, end),
            "until": min(end, now()),
            "partial": end > now(),
        }
        check_id = str(new_ulid())
        with self._db.transaction() as conn:
            if found is not None:
                conn.execute(
                    "DELETE FROM mindpool_spot_check_items WHERE check_id = ?", (found["id"],)
                )
                conn.execute("DELETE FROM mindpool_spot_checks WHERE id = ?", (found["id"],))
            conn.execute(
                "INSERT INTO mindpool_spot_checks(id, month, created_at, created_by, totals) "
                "VALUES (?, ?, ?, ?, ?)",
                (check_id, month, now(), user_id, json.dumps(totals)),
            )
            for record_id, uid, ts in picked:
                conn.execute(
                    "INSERT INTO mindpool_spot_check_items"
                    "(id, check_id, record_id, user_id, record_ts) VALUES (?, ?, ?, ?, ?)",
                    (new_ulid(), check_id, record_id, uid, ts),
                )
        return check_id

    # reading and marking
    def list(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT c.*, COUNT(i.id) AS sampled, "
                "SUM(CASE WHEN i.result <> '' THEN 1 ELSE 0 END) AS reviewed, "
                "SUM(CASE WHEN i.result = 'issue' THEN 1 ELSE 0 END) AS issues "
                "FROM mindpool_spot_checks c "
                "LEFT JOIN mindpool_spot_check_items i ON i.check_id = c.id "
                "GROUP BY c.id, c.month, c.created_at, c.created_by, c.totals "
                "ORDER BY c.month DESC LIMIT 120"
            ).fetchall()
        return [self._summary(dict(r)) for r in rows]

    @staticmethod
    def _summary(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": r["id"],
            "month": r["month"],
            "created_at": int(r["created_at"]),
            "automatic": int(r["created_by"]) == 0,
            "totals": json.loads(r["totals"]),
            "sampled": int(r["sampled"] or 0),
            "reviewed": int(r["reviewed"] or 0),
            "issues": int(r["issues"] or 0),
        }

    def get(self, check_id: str) -> dict[str, Any] | None:
        summary = next((c for c in self.list() if c["id"] == check_id), None)
        if summary is None:
            return None
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT i.*, r.project_name, r.project_alias, r.id AS found "
                "FROM mindpool_spot_check_items i "
                "LEFT JOIN mindpool_records r ON r.id = i.record_id "
                "WHERE i.check_id = ? ORDER BY i.record_ts, i.id",
                (check_id,),
            ).fetchall()
        items = []
        for row in rows:
            r = dict(row)
            items.append(
                {
                    "id": r["id"],
                    "record_id": r["record_id"],
                    "ts": int(r["record_ts"]),
                    "user_label": self._rt.user_label(int(r["user_id"])),
                    "project": r["project_name"] or r["project_alias"] or "",
                    "gone": r["found"] is None,
                    "result": r["result"],
                    "note": r["note"],
                    "reviewed_by": self._rt.user_label(int(r["reviewed_by"]))
                    if r["reviewed_by"]
                    else "",
                    "reviewed_at": int(r["reviewed_at"]),
                }
            )
        return {**summary, "items": items}

    def mark(self, check_id: str, item_id: str, result: str, note: str, user_id: int) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE mindpool_spot_check_items SET result = ?, note = ?, reviewed_by = ?, "
                "reviewed_at = ? WHERE id = ? AND check_id = ?",
                (result, note, user_id, now(), item_id, check_id),
            )
        return int(cur.rowcount or 0) > 0

    # report
    def report(self, check_id: str) -> tuple[str, str] | None:
        """``(month, Markdown)`` of one check."""
        c = self.get(check_id)
        if c is None:
            return None
        tz = self._rt.local_midnight().tzinfo

        def day(ts: int, fmt: str = "%Y-%m-%d %H:%M") -> str:
            return datetime.fromtimestamp(ts, tz).strftime(fmt)

        def cell(text: str) -> str:
            return " ".join(text.split()).replace("|", "\\|") or "—"

        t, dlp = c["totals"], c["totals"]["dlp"]
        left = c["sampled"] - c["reviewed"]
        state = f"还有 {left} 条没看完" if left else "已全部看完"
        lines = [
            f"# {c['month']} 工作记录抽检报告",
            "",
            f"- 范围：{c['month']} 的工作模式记录"
            + (f"（截至 {day(t['until'])}，当月未结束）" if t["partial"] else ""),
            f"- 当月记录 {t['records']} 条，涉及 {t['people']} 人",
            f"- 随机抽取 {c['sampled']} 条，{state}；发现问题 {c['issues']} 条",
            f"- 敏感内容检查：阻断 {dlp['block']} 件，脱敏 {dlp['mask']} 件，"
            f"提醒 {dlp['remind']} 件，员工申诉 {dlp['appeals']} 件",
            f"- 抽取时间：{day(c['created_at'])}（{'系统自动' if c['automatic'] else '审计员手动'}）",
            "",
            "## 发现的问题",
            "",
        ]
        issues = [i for i in c["items"] if i["result"] == "issue"]
        lines += [
            f"{n}. {day(i['ts'])}，{i['user_label']}，项目 {cell(i['project'])}：{cell(i['note'])}"
            for n, i in enumerate(issues, start=1)
        ] or ["没有发现问题。" if not left else "目前没有发现问题。"]
        lines += [
            "",
            "## 抽检明细",
            "",
            "| 时间 | 员工 | 项目 | 结果 | 说明 | 检查人 | 记录编号 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        names = {"ok": "正常", "issue": "有问题", "": "未看"}
        for i in c["items"]:
            result = names[i["result"]] + ("（记录已删除）" if i["gone"] else "")
            lines.append(
                f"| {day(i['ts'])} | {cell(i['user_label'])} | {cell(i['project'])} | {result} | "
                f"{cell(i['note'])} | {cell(i['reviewed_by'])} | {i['record_id']} |"
            )
        return c["month"], "\n".join(lines) + "\n"
