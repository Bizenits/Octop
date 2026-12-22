"""Who searched or read company knowledge, through which way in, and what they got.

The search words are not kept: they are the employee's own text, and full work
records already hold them where the company collects those. Rows follow the
work records' retention setting and go when the person's data is deleted.
"""

from __future__ import annotations

import json
from typing import Any

from octop.infra.utils.ulid import new_ulid

from .store import now

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_knowledge_access (
        id      TEXT PRIMARY KEY,
        ts      BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        via     TEXT NOT NULL,
        action  TEXT NOT NULL,
        items   TEXT NOT NULL,
        docs    TEXT NOT NULL,
        found   INTEGER NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_knowledge_access_ts ON mindpool_knowledge_access(ts)",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_knowledge_access_user "
    "ON mindpool_knowledge_access(user_id, ts)",
)


class KnowledgeLog:
    def __init__(self, rt: Any) -> None:
        self._rt = rt
        self._db = rt.server.services.db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def add(
        self,
        *,
        user_id: int,
        via: str,
        action: str,
        items: list[str],
        docs: list[str] | None = None,
        found: bool,
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_knowledge_access"
                "(id, ts, user_id, via, action, items, docs, found) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_ulid(),
                    now(),
                    user_id,
                    via,
                    action,
                    json.dumps(items),
                    json.dumps(docs or [], ensure_ascii=False),
                    int(found),
                ),
            )
        self._rt.maybe_purge_records()

    def purge(self, older_than_days: int) -> None:
        if older_than_days <= 0:
            return
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_knowledge_access WHERE ts < ?",
                (now() - older_than_days * 86400,),
            )

    def list(
        self,
        limit: int = 50,
        offset: int = 0,
        user_id: int | None = None,
        *,
        for_admin: bool = False,
    ) -> dict[str, Any]:
        where, args = ("WHERE user_id = ?", (user_id,)) if user_id is not None else ("", ())
        with self._db.connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS n FROM mindpool_knowledge_access {where}", args
            ).fetchone()
            rows = conn.execute(
                f"SELECT * FROM mindpool_knowledge_access {where} ORDER BY ts DESC, id DESC "
                "LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ).fetchall()
        found = [dict(r) for r in rows]
        titles = self.titles({i for r in found for i in json.loads(r["items"])})
        labels = {int(r["user_id"]): "" for r in found}
        for uid in labels:
            labels[uid] = self._rt.user_label(uid)
        return {
            "total": int(dict(total)["n"]),
            "rows": [
                {
                    "id": r["id"],
                    "ts": int(r["ts"]),
                    "user_label": labels[int(r["user_id"])],
                    "via": r["via"],
                    "action": r["action"],
                    "found": bool(r["found"]),
                    # A refused read must not tell the reader the item's title.
                    "items": [
                        titles.get(i, i) if r["found"] or for_admin else i
                        for i in json.loads(r["items"])
                    ],
                    "docs": json.loads(r["docs"]),
                }
                for r in found
            ],
        }

    def titles(self, ids: set[str]) -> dict[str, str]:
        if not ids:
            return {}
        marks = ", ".join("?" for _ in ids)
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT id, title FROM mindpool_knowledge WHERE id IN ({marks})", tuple(ids)
            ).fetchall()
        return {str(dict(r)["id"]): str(dict(r)["title"]) for r in rows}
