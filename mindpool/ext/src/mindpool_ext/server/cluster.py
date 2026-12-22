"""Running several server instances (batch 16).

Requests can go to any instance behind a load balancer; they share the database
(PostgreSQL), and the folders for archived results and record bodies when those
are on disk. Two things must not happen twice:

- Background jobs (analysis, spot checks, organization sync, server jobs,
  document sources): an instance runs a job's turn only while it holds that
  job's lease, a row in ``mindpool_leases`` that it renews and others wait out.
- Rate limits: per-person call counts per minute live in the database, so the
  limit holds across instances.
"""

from __future__ import annotations

import os
import socket
import uuid
from typing import Any

from .store import now

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_leases (
        name       TEXT PRIMARY KEY,
        holder     TEXT NOT NULL,
        expires_at BIGINT NOT NULL,
        renewed_at BIGINT NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_rate (
        key     TEXT NOT NULL,
        win     BIGINT NOT NULL,
        n       BIGINT NOT NULL DEFAULT 0,
        PRIMARY KEY (key, win)
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_instances (
        id         TEXT PRIMARY KEY,
        host       TEXT NOT NULL DEFAULT '',
        version    TEXT NOT NULL DEFAULT '',
        started_at BIGINT NOT NULL,
        seen_at    BIGINT NOT NULL
    )""",
)


def instance_id() -> str:
    return os.environ.get("MINDPOOL_INSTANCE_ID") or (
        f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    )


class Cluster:
    def __init__(self, db: Any, me: str | None = None) -> None:
        self._db = db
        self.me = me or instance_id()
        self._pruned = 0

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def lead(self, name: str, ttl: int) -> bool:
        """Hold the lease ``name`` for ``ttl`` seconds; False while another instance holds it."""
        t = now()
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT holder, expires_at FROM mindpool_leases WHERE name = ?", (name,)
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO mindpool_leases(name, holder, expires_at, renewed_at) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT (name) DO NOTHING",
                    (name, self.me, t + ttl, t),
                )
            else:
                d = dict(row)
                if d["holder"] != self.me and int(d["expires_at"]) > t:
                    return False
                # Taking over only if nobody renewed it meanwhile.
                conn.execute(
                    "UPDATE mindpool_leases SET holder = ?, expires_at = ?, renewed_at = ? "
                    "WHERE name = ? AND (holder = ? OR expires_at <= ?)",
                    (self.me, t + ttl, t, name, self.me, t),
                )
            got = conn.execute(
                "SELECT holder FROM mindpool_leases WHERE name = ?", (name,)
            ).fetchone()
        return got is not None and dict(got)["holder"] == self.me

    def release(self, name: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_leases WHERE name = ? AND holder = ?", (name, self.me)
            )

    def leases(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM mindpool_leases ORDER BY name"
            ).fetchall()]  # fmt: skip
        t = now()
        for r in rows:
            r["active"] = int(r["expires_at"]) > t
            r["mine"] = r["holder"] == self.me
        return rows

    def hit(self, key: str, window_seconds: int = 60) -> int:
        """Count one call for ``key`` in the current window; returns the count so far."""
        t = now()
        window = t - t % window_seconds
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_rate(key, win, n) VALUES (?, ?, 1) "
                "ON CONFLICT (key, win) DO UPDATE SET n = mindpool_rate.n + 1",
                (key, window),
            )
            row = conn.execute(
                "SELECT n FROM mindpool_rate WHERE key = ? AND win = ?", (key, window)
            ).fetchone()
            if t - self._pruned > 300:
                self._pruned = t
                conn.execute("DELETE FROM mindpool_rate WHERE win < ?", (t - 3600,))
        return int(dict(row)["n"]) if row else 1

    def heartbeat(self, version: str, host: str = "") -> None:
        t = now()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_instances(id, host, version, started_at, seen_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET seen_at = excluded.seen_at, "
                "version = excluded.version",
                (self.me, host or socket.gethostname(), version, t, t),
            )
            conn.execute("DELETE FROM mindpool_instances WHERE seen_at < ?", (t - 7 * 86400,))

    def instances(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM mindpool_instances ORDER BY started_at"
            ).fetchall()]  # fmt: skip
        t = now()
        for r in rows:
            r["alive"] = t - int(r["seen_at"]) < 180
            r["me"] = r["id"] == self.me
        return rows
