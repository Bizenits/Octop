"""One search over everything that is logged about people with extra rights.

Sources: changes on the Mindpool admin pages, views of employees' records,
data deletions, notice confirmations, and Octop's own log (sign-ins, accounts,
security settings). Nothing is copied; the tables are read together.
"""

from __future__ import annotations

import json
from typing import Any

# kind → the same nine columns from each table.
SOURCES = {
    "change": "SELECT 'change' AS kind, id, ts, user_id AS actor, '' AS actor_name, "
    "0 AS subject, action, target, changes AS detail FROM mindpool_admin_log",
    "view": "SELECT 'view' AS kind, id, ts, viewer_id AS actor, '' AS actor_name, "
    "owner_id AS subject, action, record_id AS target, '' AS detail FROM mindpool_record_views",
    "erasure": "SELECT 'erasure' AS kind, id, ts, done_by AS actor, '' AS actor_name, "
    "user_id AS subject, 'erase' AS action, user_label AS target, counts AS detail "
    "FROM mindpool_erasures",
    "consent": "SELECT 'consent' AS kind, id, ts, user_id AS actor, '' AS actor_name, "
    "user_id AS subject, 'confirm' AS action, CAST(version AS TEXT) AS target, '' AS detail "
    "FROM mindpool_consents",
    "system": "SELECT 'system' AS kind, CAST(l.id AS TEXT) AS id, l.ts AS ts, "
    "COALESCE(u.id, 0) AS actor, COALESCE(l.actor, '') AS actor_name, 0 AS subject, "
    "l.action AS action, COALESCE(l.target, '') AS target, COALESCE(l.payload, '') AS detail "
    "FROM audit_log l LEFT JOIN users u ON u.username = l.actor",
}
_MAX_DETAIL = 500


class Audit:
    def __init__(self, rt: Any) -> None:
        self._rt = rt
        self._db = rt.server.services.db

    def search(
        self,
        *,
        kind: str = "",
        actor: int | None = None,
        subject: int | None = None,
        action: str = "",
        since: int = 0,
        until: int = 0,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        picked = [SOURCES[kind]] if kind in SOURCES else list(SOURCES.values())
        # Time is the filter that keeps this fast; put it inside each part.
        parts, args = [], []
        for sql in picked:
            alias = "l.ts" if "audit_log" in sql else "ts"
            parts.append(f"{sql} WHERE {alias} >= ?" + (f" AND {alias} < ?" if until else ""))
            args += [since, until] if until else [since]
        union = " UNION ALL ".join(parts)
        where, more = [], []
        for cond, value in (("actor = ?", actor), ("subject = ?", subject), ("action = ?", action)):
            if value:
                where.append(cond)
                more.append(value)
        cond = f" WHERE {' AND '.join(where)}" if where else ""
        with self._db.connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS n FROM ({union}) t{cond}", (*args, *more)
            ).fetchone()
            rows = conn.execute(
                f"SELECT * FROM ({union}) t{cond} ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?",
                (*args, *more, limit, offset),
            ).fetchall()
            # What there is to pick from in this period, whatever else is picked.
            actions = conn.execute(
                f"SELECT DISTINCT kind, action FROM ({union}) t ORDER BY kind, action", args
            ).fetchall()
        return {
            "total": int(dict(total)["n"]),
            "rows": self._views([dict(r) for r in rows]),
            "actions": [dict(a) for a in actions],
        }

    def _views(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        labels = self._rt.admin_log.labels()
        out = []
        for r in rows:
            actor, subject = int(r["actor"]), int(r["subject"])
            view = {
                "id": f"{r['kind']}:{r['id']}",
                "kind": r["kind"],
                "ts": int(r["ts"]),
                "actor": labels.user(actor) if actor else (r["actor_name"] or labels.user(0)),
                "subject": labels.user(subject) if subject else "",
                "action": r["action"],
                "target": r["target"],
                "detail": "",
                "changes": [],
            }
            if r["kind"] == "change":
                view["target"] = labels.target(json.loads(r["target"]))
                view["changes"] = labels.changes(json.loads(r["detail"]))
            elif r["kind"] == "system":
                view["detail"] = str(r["detail"])[:_MAX_DETAIL]
            elif r["kind"] == "erasure":
                view["subject"], view["target"] = r["target"], ""
            out.append(view)
        return out
