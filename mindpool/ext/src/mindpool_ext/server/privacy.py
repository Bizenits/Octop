"""Deleting what the company server holds about one employee.

Work content goes: records, scores, usage events, call sessions, alerts and
knowledge that was not adopted. Counts that others rely on stay without the
person: gateway usage and adopted knowledge move to user 0. The audit trail
(who looked at records, who confirmed the notice, what admins changed, and
this deletion) stays.
"""

from __future__ import annotations

import json
from typing import Any

from octop.infra.utils.ulid import new_ulid

from .store import now

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_erasures (
        id         TEXT PRIMARY KEY,
        ts         BIGINT NOT NULL,
        user_id    BIGINT NOT NULL,
        user_label TEXT NOT NULL,
        done_by    BIGINT NOT NULL,
        counts     TEXT NOT NULL
    )""",
)

# What is removed: label → (table, extra condition).
DELETED = {
    "records": ("mindpool_records", ""),
    "assessments": ("mindpool_assessments", ""),
    "events": ("mindpool_events", ""),
    "sessions": ("mindpool_sessions", ""),
    "enrollments": ("mindpool_enrollments", ""),
    "tokens": ("mindpool_oauth_grants", ""),
    "twin": ("mindpool_twin_items", ""),
    "twin_skips": ("mindpool_twin_skips", ""),
    "knowledge_access": ("mindpool_knowledge_access", ""),
    "dlp_events": ("mindpool_dlp_events", ""),
    "knowledge_not_adopted": ("mindpool_knowledge", " AND status <> 'approved'"),
    "feedback": ("mindpool_feedback", ""),
    "skill_submissions": ("mindpool_skill_submissions", ""),
    "archives": ("mindpool_archives", ""),
    "exception": ("mindpool_person_exceptions", ""),
    "feishu": ("mindpool_feishu_users", ""),
    "live": ("mindpool_live", ""),
    "live_stops": ("mindpool_live_stops", ""),
}
# What stays without the person.
ANONYMISED = {
    "usage": ("mindpool_gateway_usage", ""),
    "spot_checks": ("mindpool_spot_check_items", ""),
    "knowledge_adopted": ("mindpool_knowledge", " AND status = 'approved'"),
}


class PrivacyStore:
    def __init__(self, db: Any) -> None:
        self._db = db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def counts(self, user_id: int) -> dict[str, int]:
        out = {}
        with self._db.connect() as conn:
            for label, (table, cond) in {**DELETED, **ANONYMISED}.items():
                r = conn.execute(
                    f"SELECT COUNT(*) AS n FROM {table} WHERE user_id = ?{cond}", (user_id,)
                ).fetchone()
                out[label] = int(dict(r)["n"])
            r = conn.execute(
                "SELECT COUNT(*) AS n FROM mindpool_devices WHERE user_id = ?", (user_id,)
            ).fetchone()
            out["devices"] = int(dict(r)["n"])
        return out

    def erase(
        self, user_id: int, label: str, done_by: int, *, drop_adopted: bool
    ) -> dict[str, int]:
        counts = self.counts(user_id)
        with self._db.transaction() as conn:
            for table, cond in DELETED.values():
                conn.execute(f"DELETE FROM {table} WHERE user_id = ?{cond}", (user_id,))
            if drop_adopted:
                conn.execute("DELETE FROM mindpool_knowledge WHERE user_id = ?", (user_id,))
            for table, cond in ANONYMISED.values():
                conn.execute(f"UPDATE {table} SET user_id = 0 WHERE user_id = ?{cond}", (user_id,))
            conn.execute("DELETE FROM mindpool_oauth_codes WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM mindpool_twins WHERE user_id = ?", (user_id,))
            conn.execute(
                "UPDATE mindpool_twins SET successor_id = 0 WHERE successor_id = ?", (user_id,)
            )
            conn.execute(
                "DELETE FROM mindpool_alerts WHERE scope = 'user' AND subject LIKE ?",
                (f"{user_id}/%",),
            )
            # The row stays so usage still knows its mode; nothing in it names the
            # person or computer, and the computer has to enroll again.
            conn.execute(
                "UPDATE mindpool_devices SET user_id = 0, name = '', os = '', instance_id = '', "
                "status = 'revoked', revoked_at = CASE WHEN revoked_at = 0 THEN ? "
                "ELSE revoked_at END WHERE user_id = ?",
                (now(), user_id),
            )
            conn.execute(
                "INSERT INTO mindpool_erasures(id, ts, user_id, user_label, done_by, counts) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (new_ulid(), now(), user_id, label, done_by, json.dumps(counts)),
            )
        return counts

    def erasures(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mindpool_erasures ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [{**dict(r), "counts": json.loads(dict(r)["counts"])} for r in rows]
