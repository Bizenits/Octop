"""Server-side tables, kept in Octop's own control-plane database.

Tables are prefixed ``mindpool_`` and created with ``IF NOT EXISTS`` so the
extension needs no change to Octop's numbered migrations. Every primary key is
TEXT and every number BIGINT, which reads the same on SQLite and PostgreSQL.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any

from octop.infra.utils.ulid import new_ulid

from . import blobstore
from .changes import note_changes

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_devices (
        device_id      TEXT PRIMARY KEY,
        user_id        BIGINT NOT NULL,
        token_hash     TEXT NOT NULL UNIQUE,
        name           TEXT NOT NULL DEFAULT '',
        os             TEXT NOT NULL DEFAULT '',
        client_version TEXT NOT NULL DEFAULT '',
        instance_id    TEXT NOT NULL DEFAULT '',
        status         TEXT NOT NULL DEFAULT 'active',
        created_at     BIGINT NOT NULL,
        last_seen_at   BIGINT NOT NULL DEFAULT 0,
        revoked_at     BIGINT NOT NULL DEFAULT 0,
        mode           TEXT NOT NULL DEFAULT 'work'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_devices_user ON mindpool_devices(user_id)",
    """CREATE TABLE IF NOT EXISTS mindpool_enrollments (
        device_code_hash TEXT PRIMARY KEY,
        user_code        TEXT NOT NULL UNIQUE,
        device_json      TEXT NOT NULL,
        status           TEXT NOT NULL DEFAULT 'pending',
        user_id          BIGINT NOT NULL DEFAULT 0,
        device_id        TEXT NOT NULL DEFAULT '',
        created_at       BIGINT NOT NULL,
        expires_at       BIGINT NOT NULL,
        redirect_uri     TEXT NOT NULL DEFAULT '',
        confirm_hash     TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_policies (
        name       TEXT PRIMARY KEY,
        body       TEXT NOT NULL,
        version    BIGINT NOT NULL,
        updated_at BIGINT NOT NULL,
        updated_by BIGINT NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_gateway_usage (
        id             TEXT PRIMARY KEY,
        ts             BIGINT NOT NULL,
        user_id        BIGINT NOT NULL,
        device_id      TEXT NOT NULL,
        model          TEXT NOT NULL,
        provider       TEXT NOT NULL,
        upstream_model TEXT NOT NULL,
        input_tokens   BIGINT NOT NULL DEFAULT 0,
        output_tokens  BIGINT NOT NULL DEFAULT 0,
        total_tokens   BIGINT NOT NULL DEFAULT 0,
        latency_ms     BIGINT NOT NULL DEFAULT 0,
        status         TEXT NOT NULL DEFAULT 'ok',
        session_id     TEXT NOT NULL DEFAULT '',
        project_alias  TEXT NOT NULL DEFAULT '',
        department_id  TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_gw_user_ts ON mindpool_gateway_usage(user_id, ts)",
    # Tokens and calls per local day, kept as calls are metered: what quota
    # checks read, so they stay fast however many calls the month has.
    """CREATE TABLE IF NOT EXISTS mindpool_usage_daily (
        day           TEXT NOT NULL,
        user_id       BIGINT NOT NULL,
        mode          TEXT NOT NULL,
        department_id TEXT NOT NULL DEFAULT '',
        calls         BIGINT NOT NULL DEFAULT 0,
        tokens        BIGINT NOT NULL DEFAULT 0,
        PRIMARY KEY (day, user_id, mode, department_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_usage_daily_dept ON mindpool_usage_daily(department_id, day)",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_gw_ts ON mindpool_gateway_usage(ts)",
    """CREATE TABLE IF NOT EXISTS mindpool_sessions (
        id            TEXT PRIMARY KEY,
        device_id     TEXT NOT NULL,
        user_id       BIGINT NOT NULL,
        session_id    TEXT NOT NULL,
        project_alias TEXT NOT NULL DEFAULT '',
        ticket_hash   TEXT NOT NULL UNIQUE,
        created_at    BIGINT NOT NULL,
        expires_at    BIGINT NOT NULL,
        last_used_at  BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_sessions_device ON mindpool_sessions(device_id)",
    """CREATE TABLE IF NOT EXISTS mindpool_events (
        id          TEXT PRIMARY KEY,
        ts          BIGINT NOT NULL,
        received_at BIGINT NOT NULL,
        user_id     BIGINT NOT NULL,
        device_id   TEXT NOT NULL,
        kind        TEXT NOT NULL,
        level       TEXT NOT NULL,
        payload     TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_events_ts ON mindpool_events(ts)",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_events_user ON mindpool_events(user_id, ts)",
    # One row per AI turn in work mode (see records_shape.py). body holds the
    # shaped record as JSON; the other columns are for listing and search.
    """CREATE TABLE IF NOT EXISTS mindpool_records (
        id            TEXT PRIMARY KEY,
        ts            BIGINT NOT NULL,
        received_at   BIGINT NOT NULL,
        user_id       BIGINT NOT NULL,
        device_id     TEXT NOT NULL,
        level         TEXT NOT NULL,
        project_alias TEXT NOT NULL DEFAULT '',
        project_name  TEXT NOT NULL DEFAULT '',
        title         TEXT NOT NULL DEFAULT '',
        question      TEXT NOT NULL DEFAULT '',
        model         TEXT NOT NULL DEFAULT '',
        outcome       TEXT NOT NULL DEFAULT '',
        tokens        BIGINT NOT NULL DEFAULT 0,
        file_count    BIGINT NOT NULL DEFAULT 0,
        tool_count    BIGINT NOT NULL DEFAULT 0,
        body          TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_records_user ON mindpool_records(user_id, ts)",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_records_ts ON mindpool_records(ts)",
    # Who looked at whose work records, and when.
    """CREATE TABLE IF NOT EXISTS mindpool_record_views (
        id        TEXT PRIMARY KEY,
        ts        BIGINT NOT NULL,
        viewer_id BIGINT NOT NULL,
        owner_id  BIGINT NOT NULL,
        record_id TEXT NOT NULL DEFAULT '',
        action    TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_record_views_ts ON mindpool_record_views(ts)",
    # Skill packages and experts the company publishes to work instances.
    """CREATE TABLE IF NOT EXISTS mindpool_catalog (
        kind       TEXT NOT NULL,
        ref_id     TEXT NOT NULL,
        required   INTEGER NOT NULL DEFAULT 0,
        note       TEXT NOT NULL DEFAULT '',
        updated_at BIGINT NOT NULL,
        updated_by BIGINT NOT NULL,
        group_ids  TEXT NOT NULL DEFAULT '[]',
        PRIMARY KEY (kind, ref_id)
    )""",
    # Each time an employee confirms the work-record notice on a device.
    """CREATE TABLE IF NOT EXISTS mindpool_consents (
        id        TEXT PRIMARY KEY,
        ts        BIGINT NOT NULL,
        user_id   BIGINT NOT NULL,
        device_id TEXT NOT NULL,
        version   BIGINT NOT NULL
    )""",
)

ENROLL_TTL_SECONDS = 600
TICKET_TTL_SECONDS = 12 * 3600
# No 0/O/1/I so a code read aloud or copied by hand stays unambiguous.
_USER_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


MIGRATIONS = (
    "ALTER TABLE mindpool_enrollments ADD COLUMN redirect_uri TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE mindpool_enrollments ADD COLUMN confirm_hash TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE mindpool_devices ADD COLUMN mode TEXT NOT NULL DEFAULT 'work'",
    # The department a call counted against when it was made.
    "ALTER TABLE mindpool_gateway_usage ADD COLUMN department_id TEXT NOT NULL DEFAULT ''",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_gw_dept_ts "
    "ON mindpool_gateway_usage(department_id, ts)",
    # User groups a catalog item is for; empty: everyone.
    "ALTER TABLE mindpool_catalog ADD COLUMN group_ids TEXT NOT NULL DEFAULT '[]'",
    # User groups an adopted knowledge item is for; empty: everyone.
    "ALTER TABLE mindpool_knowledge ADD COLUMN group_ids TEXT NOT NULL DEFAULT '[]'",
)

DEVICE_MODES = ("work", "personal")
# SQL for the mode of the device that wrote a row of table ``t``.
_MODE_OF = (
    "COALESCE((SELECT d.mode FROM mindpool_devices d WHERE d.device_id = {t}.device_id), 'work')"
)


def device_mode(value: Any) -> str:
    v = str(value or "work")
    return v if v in DEVICE_MODES else "work"


def now() -> int:
    return int(time.time())


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_user_code() -> str:
    raw = "".join(secrets.choice(_USER_CODE_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def normalize_user_code(code: str) -> str:
    raw = "".join(ch for ch in code.upper() if ch.isalnum())
    return f"{raw[:4]}-{raw[4:]}" if len(raw) == 8 else raw


def _row(r: Any) -> dict[str, Any]:
    return dict(r) if r is not None else {}


@dataclass(frozen=True)
class Device:
    device_id: str
    user_id: int
    name: str
    os: str
    client_version: str
    instance_id: str
    status: str
    created_at: int
    last_seen_at: int
    revoked_at: int
    mode: str = "work"

    @classmethod
    def from_row(cls, r: Any) -> Device:
        d = _row(r)
        return cls(
            device_id=str(d["device_id"]),
            user_id=int(d["user_id"]),
            name=str(d["name"]),
            os=str(d["os"]),
            client_version=str(d["client_version"]),
            instance_id=str(d["instance_id"]),
            status=str(d["status"]),
            created_at=int(d["created_at"]),
            last_seen_at=int(d["last_seen_at"]),
            revoked_at=int(d["revoked_at"]),
            mode=device_mode(d.get("mode")),
        )

    def public(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "user_id": self.user_id,
            "name": self.name,
            "os": self.os,
            "client_version": self.client_version,
            "status": self.status,
            "created_at": self.created_at,
            "last_seen_at": self.last_seen_at,
            "revoked_at": self.revoked_at,
            "mode": self.mode,
        }


class MindpoolStore:
    def __init__(self, db: Any) -> None:
        self._db = db
        # Local day of a timestamp, set by the server runtime (its time zone).
        self.day_of: Any = None

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)
        # Columns added after the first release; ADD COLUMN fails when present.
        for stmt in MIGRATIONS:
            try:
                with self._db.transaction() as conn:
                    conn.execute(stmt)
            except Exception:  # noqa: BLE001 - column already there
                pass

    # ── Enrollment ────────────────────────────────────────────────────────

    def start_enrollment(
        self, device: dict[str, str], redirect_uri: str = ""
    ) -> tuple[str, str, int]:
        """Return ``(device_code, user_code, expires_at)``; the device code is shown once.

        With ``redirect_uri`` (a loopback address on the computer that asked),
        approval sends the browser back there with a one-time confirm value,
        and the token is only issued to a poll that presents it. That ties the
        sign-in to the browser on the same computer.
        """
        device_code = secrets.token_urlsafe(32)
        ts = now()
        expires = ts + ENROLL_TTL_SECONDS
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_enrollments WHERE expires_at < ?", (ts - 3600,))
            for _ in range(5):
                user_code = new_user_code()
                taken = conn.execute(
                    "SELECT 1 FROM mindpool_enrollments WHERE user_code = ?", (user_code,)
                ).fetchone()
                if not taken:
                    break
            conn.execute(
                "INSERT INTO mindpool_enrollments(device_code_hash, user_code, device_json, "
                "status, created_at, expires_at, redirect_uri) "
                "VALUES (?, ?, ?, 'pending', ?, ?, ?)",
                (token_hash(device_code), user_code, json.dumps(device), ts, expires, redirect_uri),
            )
        return device_code, user_code, expires

    def get_enrollment_by_user_code(self, user_code: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_enrollments WHERE user_code = ?",
                (normalize_user_code(user_code),),
            ).fetchone()
        if r is None:
            return None
        d = _row(r)
        d["device"] = json.loads(d.pop("device_json") or "{}")
        return d

    def decide_enrollment(
        self, user_code: str, user_id: int, approve: bool
    ) -> tuple[str, str | None]:
        """Approve or deny a pending code.

        Returns ``(status, confirm)``; ``confirm`` is set when the enrollment
        came with a loopback redirect and was approved just now.
        """
        code = normalize_user_code(user_code)
        ts = now()
        with self._db.transaction() as conn:
            r = conn.execute(
                "SELECT status, expires_at, redirect_uri FROM mindpool_enrollments "
                "WHERE user_code = ?",
                (code,),
            ).fetchone()
            if r is None:
                return "not_found", None
            d = _row(r)
            if d["status"] != "pending":
                return str(d["status"]), None
            if int(d["expires_at"]) < ts:
                return "expired", None
            status = "approved" if approve else "denied"
            confirm = secrets.token_urlsafe(24) if approve and d["redirect_uri"] else None
            conn.execute(
                "UPDATE mindpool_enrollments SET status = ?, user_id = ?, confirm_hash = ? "
                "WHERE user_code = ?",
                (status, user_id, token_hash(confirm) if confirm else "", code),
            )
        return status, confirm

    def poll_enrollment(
        self, device_code: str, confirm: str = ""
    ) -> tuple[str, Device | None, str | None]:
        """``(status, device, device_token)``; the token is issued exactly once.

        An approved enrollment that came with a redirect stays
        ``awaiting_confirm`` until the poll carries the confirm value that the
        approval sent to the loopback address.
        """
        h = token_hash(device_code)
        ts = now()
        with self._db.transaction() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_enrollments WHERE device_code_hash = ?", (h,)
            ).fetchone()
            if r is None:
                return "not_found", None, None
            d = _row(r)
            status = str(d["status"])
            if status == "pending" and int(d["expires_at"]) < ts:
                return "expired", None, None
            if status != "approved":
                return status, None, None
            if d.get("confirm_hash") and not (
                confirm and secrets.compare_digest(token_hash(confirm), str(d["confirm_hash"]))
            ):
                return "awaiting_confirm", None, None
            info = json.loads(d["device_json"] or "{}")
            token = "mpd_" + secrets.token_urlsafe(32)
            device_id = new_ulid()
            conn.execute(
                "INSERT INTO mindpool_devices(device_id, user_id, token_hash, name, os, "
                "client_version, instance_id, status, created_at, last_seen_at, mode) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)",
                (
                    device_id,
                    int(d["user_id"]),
                    token_hash(token),
                    str(info.get("name", ""))[:120],
                    str(info.get("os", ""))[:60],
                    str(info.get("client_version", ""))[:40],
                    str(info.get("instance_id", ""))[:80],
                    ts,
                    ts,
                    device_mode(info.get("mode")),
                ),
            )
            conn.execute(
                "UPDATE mindpool_enrollments SET status = 'consumed', device_id = ? "
                "WHERE device_code_hash = ?",
                (device_id, h),
            )
            row = conn.execute(
                "SELECT * FROM mindpool_devices WHERE device_id = ?", (device_id,)
            ).fetchone()
        return "approved", Device.from_row(row), token

    # ── Devices ───────────────────────────────────────────────────────────

    def device_for_token(self, token: str) -> Device | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_devices WHERE token_hash = ?", (token_hash(token),)
            ).fetchone()
        return Device.from_row(r) if r else None

    def get_device(self, device_id: str) -> Device | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_devices WHERE device_id = ?", (device_id,)
            ).fetchone()
        return Device.from_row(r) if r else None

    def touch_device(self, device_id: str, client_version: str | None = None) -> None:
        with self._db.transaction() as conn:
            if client_version:
                conn.execute(
                    "UPDATE mindpool_devices SET last_seen_at = ?, client_version = ? "
                    "WHERE device_id = ?",
                    (now(), client_version[:40], device_id),
                )
            else:
                conn.execute(
                    "UPDATE mindpool_devices SET last_seen_at = ? WHERE device_id = ?",
                    (now(), device_id),
                )

    def list_devices(self, user_id: int | None = None) -> list[Device]:
        sql = "SELECT * FROM mindpool_devices"
        params: tuple[Any, ...] = ()
        if user_id is not None:
            sql += " WHERE user_id = ?"
            params = (user_id,)
        sql += " ORDER BY created_at DESC"
        with self._db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [Device.from_row(r) for r in rows]

    def revoke_device(self, device_id: str) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE mindpool_devices SET status = 'revoked', revoked_at = ? "
                "WHERE device_id = ? AND status = 'active'",
                (now(), device_id),
            )
            return bool(getattr(cur, "rowcount", 0))

    # ── Policy ────────────────────────────────────────────────────────────

    def get_policy(self, name: str = "default") -> tuple[dict[str, Any] | None, int]:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT body, version FROM mindpool_policies WHERE name = ?", (name,)
            ).fetchone()
        if r is None:
            return None, 0
        d = _row(r)
        return json.loads(d["body"]), int(d["version"])

    def put_policy(self, body: dict[str, Any], user_id: int, name: str = "default") -> int:
        from .admin_log import setting_defaults

        ts = now()
        old, _ = self.get_policy(name)
        with self._db.transaction() as conn:
            r = conn.execute(
                "SELECT version FROM mindpool_policies WHERE name = ?", (name,)
            ).fetchone()
            if r is None:
                version = 1
                conn.execute(
                    "INSERT INTO mindpool_policies(name, body, version, updated_at, updated_by) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (name, json.dumps(body), version, ts, user_id),
                )
            else:
                version = int(_row(r)["version"]) + 1
                conn.execute(
                    "UPDATE mindpool_policies SET body = ?, version = ?, updated_at = ?, "
                    "updated_by = ? WHERE name = ?",
                    (json.dumps(body), version, ts, user_id, name),
                )
        if name != "duties_proposal":  # access.py notes what is proposed
            note_changes({**setting_defaults(name), **(old or {})}, body)
        return version

    # ── Work sessions and call tickets ────────────────────────────────────

    def register_session(
        self, device: Device, session_id: str, project_alias: str
    ) -> tuple[str, int]:
        """Register (or renew) a work session; return a fresh call ticket and its expiry."""
        ticket = "mpt_" + secrets.token_urlsafe(24)
        ts = now()
        expires = ts + TICKET_TTL_SECONDS
        key = f"{device.device_id}:{session_id}"
        with self._db.transaction() as conn:
            r = conn.execute("SELECT 1 FROM mindpool_sessions WHERE id = ?", (key,)).fetchone()
            if r is None:
                conn.execute(
                    "INSERT INTO mindpool_sessions(id, device_id, user_id, session_id, "
                    "project_alias, ticket_hash, created_at, expires_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        key,
                        device.device_id,
                        device.user_id,
                        session_id,
                        project_alias,
                        token_hash(ticket),
                        ts,
                        expires,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE mindpool_sessions SET ticket_hash = ?, expires_at = ?, "
                    "project_alias = ? WHERE id = ?",
                    (token_hash(ticket), expires, project_alias, key),
                )
        return ticket, expires

    def session_for_ticket(self, ticket: str, device_id: str) -> dict[str, Any] | None:
        """The session a ticket belongs to, if it is this device's and still valid."""
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_sessions WHERE ticket_hash = ?", (token_hash(ticket),)
            ).fetchone()
        if r is None:
            return None
        d = _row(r)
        if d["device_id"] != device_id or int(d["expires_at"]) < now():
            return None
        return d

    def list_sessions(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT s.*, COALESCE(SUM(g.total_tokens), 0) AS total_tokens, "
                "COUNT(g.id) AS calls FROM mindpool_sessions s "
                "LEFT JOIN mindpool_gateway_usage g "
                "ON g.device_id = s.device_id AND g.session_id = s.session_id "
                "GROUP BY s.id, s.device_id, s.user_id, s.session_id, s.project_alias, "
                "s.ticket_hash, s.created_at, s.expires_at, s.last_used_at "
                "ORDER BY s.created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = _row(r)
            d.pop("ticket_hash", None)
            out.append(d)
        return out

    # ── Gateway ledger ────────────────────────────────────────────────────

    def record_gateway_call(
        self,
        *,
        user_id: int,
        device_id: str,
        model: str,
        provider: str,
        upstream_model: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        status: str,
        session_id: str = "",
        project_alias: str = "",
        department_id: str = "",
        day: str = "",
        mode: str = "",
    ) -> None:
        day = day or (self.day_of(now()) if self.day_of else "")
        with self._db.transaction() as conn:
            if day and not mode:
                r = conn.execute(
                    "SELECT mode FROM mindpool_devices WHERE device_id = ?", (device_id,)
                ).fetchone()
                mode = str(_row(r)["mode"]) if r else "work"
            if day:
                conn.execute(
                    "INSERT INTO mindpool_usage_daily(day, user_id, mode, department_id, calls, "
                    "tokens) VALUES (?, ?, ?, ?, 1, ?) "
                    "ON CONFLICT (day, user_id, mode, department_id) DO UPDATE SET "
                    "calls = mindpool_usage_daily.calls + 1, "
                    "tokens = mindpool_usage_daily.tokens + excluded.tokens",
                    (day, user_id, mode, department_id, input_tokens + output_tokens),
                )
            conn.execute(
                "INSERT INTO mindpool_gateway_usage(id, ts, user_id, device_id, model, provider, "
                "upstream_model, input_tokens, output_tokens, total_tokens, latency_ms, status, "
                "session_id, project_alias, department_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_ulid(),
                    now(),
                    user_id,
                    device_id,
                    model,
                    provider,
                    upstream_model,
                    input_tokens,
                    output_tokens,
                    input_tokens + output_tokens,
                    latency_ms,
                    status,
                    session_id,
                    project_alias,
                    department_id,
                ),
            )

    def daily_tokens(
        self,
        since_day: str,
        *,
        user_id: int | None = None,
        mode: str | None = None,
        department_id: str | None = None,
    ) -> int:
        """Tokens from the daily totals, from ``since_day`` (YYYY-MM-DD) on."""
        where: list[str] = ["day >= ?"]
        args: list[Any] = [since_day]
        for col, val in (("user_id", user_id), ("mode", mode), ("department_id", department_id)):
            if val is not None:
                where.append(f"{col} = ?")
                args.append(val)
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT COALESCE(SUM(tokens), 0) AS n FROM mindpool_usage_daily WHERE "
                + " AND ".join(where),
                tuple(args),
            ).fetchone()
        return int(_row(r)["n"])

    def backfill_daily(self, day_of: Any) -> int:
        """Fill the daily totals from the call log once, when they are still empty."""
        with self._db.connect() as conn:
            if conn.execute("SELECT 1 FROM mindpool_usage_daily LIMIT 1").fetchone():
                return 0
            if not conn.execute("SELECT 1 FROM mindpool_gateway_usage LIMIT 1").fetchone():
                return 0
            modes = {
                _row(r)["device_id"]: _row(r)["mode"]
                for r in conn.execute("SELECT device_id, mode FROM mindpool_devices").fetchall()
            }
            rows = conn.execute(
                "SELECT ts, user_id, device_id, department_id, total_tokens "
                "FROM mindpool_gateway_usage"
            ).fetchall()
        sums: dict[tuple[str, int, str, str], list[int]] = {}
        for r in rows:
            d = _row(r)
            key = (day_of(int(d["ts"])), int(d["user_id"]), modes.get(d["device_id"], "work"),
                   str(d["department_id"] or ""))  # fmt: skip
            acc = sums.setdefault(key, [0, 0])
            acc[0] += 1
            acc[1] += int(d["total_tokens"] or 0)
        with self._db.transaction() as conn:
            for (day, uid, mode, dept), (calls, tokens) in sums.items():
                conn.execute(
                    "INSERT INTO mindpool_usage_daily(day, user_id, mode, department_id, calls, "
                    "tokens) VALUES (?, ?, ?, ?, ?, ?)",
                    (day, uid, mode, dept, calls, tokens),
                )
        return len(sums)

    def company_tokens_since(self, since_ts: int) -> int:
        """Gateway tokens of everyone, both modes together."""
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT COALESCE(SUM(total_tokens), 0) AS n FROM mindpool_gateway_usage "
                "WHERE ts >= ?",
                (since_ts,),
            ).fetchone()
        return int(_row(r)["n"])

    def department_tokens_since(self, department_id: str, since_ts: int) -> int:
        """Gateway tokens counted against a department, both modes together."""
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT COALESCE(SUM(total_tokens), 0) AS n FROM mindpool_gateway_usage "
                "WHERE department_id = ? AND ts >= ?",
                (department_id, since_ts),
            ).fetchone()
        return int(_row(r)["n"])

    def tokens_since(self, user_id: int, since_ts: int, mode: str | None = None) -> int:
        """Gateway tokens a user spent since ``since_ts``; ``mode`` counts one mode only."""
        sql = (
            "SELECT COALESCE(SUM(u.total_tokens), 0) AS n FROM mindpool_gateway_usage u "
            "WHERE u.user_id = ? AND u.ts >= ?"
        )
        args: tuple[Any, ...] = (user_id, since_ts)
        if mode is not None:
            sql += (
                " AND u.device_id IN (SELECT device_id FROM mindpool_devices "
                "WHERE user_id = ? AND mode = ?)"
            )
            args += (user_id, mode)
        with self._db.connect() as conn:
            r = conn.execute(sql, args).fetchone()
        return int(_row(r)["n"])

    def usage_by_user(self, since_ts: int) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT user_id, project_alias, model, "
                f"{_MODE_OF.format(t='mindpool_gateway_usage')} AS mode, COUNT(*) AS calls, "
                "COALESCE(SUM(input_tokens), 0) AS input_tokens, "
                "COALESCE(SUM(output_tokens), 0) AS output_tokens, "
                "COALESCE(SUM(total_tokens), 0) AS total_tokens, "
                "COALESCE(SUM(CASE WHEN status = 'ok' THEN 0 ELSE 1 END), 0) AS errors "
                "FROM mindpool_gateway_usage WHERE ts >= ? "
                "GROUP BY user_id, project_alias, model, mode ORDER BY total_tokens DESC",
                (since_ts,),
            ).fetchall()
        return [_row(r) for r in rows]

    def own_key_usage(self, since_ts: int) -> list[dict[str, Any]]:
        """Reported usage of models people brought their own key for, shaped like
        ``usage_by_user``. These calls do not pass the gateway or count against a quota."""
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT user_id, payload, {_MODE_OF.format(t='mindpool_events')} AS mode "
                "FROM mindpool_events WHERE ts >= ? AND kind = 'usage' AND payload LIKE ?",
                (since_ts, '%"own_key": true%'),
            ).fetchall()
        groups: dict[tuple[Any, ...], dict[str, Any]] = {}
        for r in rows:
            d = _row(r)
            p = json.loads(d["payload"] or "{}")
            if p.get("own_key") is not True:
                continue
            key = (
                int(d["user_id"]),
                str(p.get("project_alias") or ""),
                str(p.get("model") or ""),
                str(d["mode"]),
            )
            g = groups.setdefault(
                key,
                {
                    **dict(zip(("user_id", "project_alias", "model", "mode"), key, strict=True)),
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "errors": 0,
                },
            )
            g["calls"] += int(p.get("model_calls") or 1)
            for k in ("input_tokens", "output_tokens", "total_tokens"):
                g[k] += int(p.get(k) or 0)
        return sorted(groups.values(), key=lambda g: int(g["total_tokens"]), reverse=True)

    # ── Reported events ───────────────────────────────────────────────────

    def add_events(self, *, user_id: int, device_id: str, events: list[dict[str, Any]]) -> int:
        """Insert events keyed by ``device_id:local_id``; replays are ignored."""
        ts = now()
        added = 0
        with self._db.transaction() as conn:
            for ev in events:
                eid = f"{device_id}:{ev['local_id']}"
                cur = conn.execute(
                    "INSERT INTO mindpool_events(id, ts, received_at, user_id, device_id, kind, "
                    "level, payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING",
                    (
                        eid,
                        int(ev.get("ts") or ts),
                        ts,
                        user_id,
                        device_id,
                        str(ev.get("kind") or "usage"),
                        str(ev.get("level") or "metadata"),
                        json.dumps(ev.get("payload") or {}, ensure_ascii=False),
                    ),
                )
                added += max(int(getattr(cur, "rowcount", 0) or 0), 0)
        return added

    def list_events(self, limit: int = 100, user_id: int | None = None) -> list[dict[str, Any]]:
        sql = f"SELECT *, {_MODE_OF.format(t='mindpool_events')} AS mode FROM mindpool_events"
        params: list[Any] = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            params.append(user_id)
        sql += " ORDER BY ts DESC LIMIT ?"
        params.append(limit)
        with self._db.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        out = []
        for r in rows:
            d = _row(r)
            d["payload"] = json.loads(d["payload"] or "{}")
            out.append(d)
        return out

    # ── Work records ──────────────────────────────────────────────────────

    def add_records(self, *, user_id: int, device_id: str, records: list[dict[str, Any]]) -> int:
        """Store shaped records keyed by ``device_id:record_id``; a resend replaces the row."""
        ts = now()
        added = 0
        with self._db.transaction() as conn:
            for rec in records:
                rid = f"{device_id}:{rec['record_id']}"
                project = rec.get("project") or {}
                tokens = int(rec.get("input_tokens") or 0) + int(rec.get("output_tokens") or 0)
                conn.execute("DELETE FROM mindpool_records WHERE id = ?", (rid,))
                conn.execute(
                    "INSERT INTO mindpool_records(id, ts, received_at, user_id, device_id, level, "
                    "project_alias, project_name, title, question, model, outcome, tokens, "
                    "file_count, tool_count, body) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rid,
                        int(rec.get("ts") or ts),
                        ts,
                        user_id,
                        device_id,
                        str(rec.get("level") or "metadata"),
                        str(project.get("alias") or "")[:40],
                        str(project.get("name") or "")[:200],
                        str(rec.get("title") or "")[:200],
                        str(rec.get("question") or "")[:500],
                        str(rec.get("model") or "")[:120],
                        str(rec.get("outcome") or "")[:20],
                        tokens,
                        int(rec.get("file_count") or 0),
                        int(rec.get("tool_count") or 0),
                        blobstore.externalize(
                            rid, int(rec.get("ts") or ts), json.dumps(rec, ensure_ascii=False)
                        ),
                    ),
                )
                added += 1
        return added

    def list_records(
        self,
        *,
        user_id: int | None = None,
        user_ids: set[int] | None = None,
        mode: str = "",
        project: str = "",
        q: str = "",
        since: int = 0,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        sql = (
            "SELECT id, ts, user_id, device_id, level, project_alias, project_name, title, "
            "question, model, outcome, tokens, file_count, tool_count, "
            f"{_MODE_OF.format(t='mindpool_records')} AS mode FROM mindpool_records "
            "WHERE ts >= ?"
        )
        params: list[Any] = [since]
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(user_id)
        if user_ids is not None:
            if not user_ids:
                return []
            sql += f" AND user_id IN ({', '.join('?' * len(user_ids))})"
            params += sorted(user_ids)
        if mode:
            sql += f" AND {_MODE_OF.format(t='mindpool_records')} = ?"
            params.append(mode)
        if project:
            sql += " AND (project_alias = ? OR project_name = ?)"
            params += [project, project]
        if q:
            like = f"%{q}%"
            sql += " AND (title LIKE ? OR question LIKE ? OR body LIKE ?)"
            params += [like, like, like]
        sql += " ORDER BY ts DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        with self._db.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [_row(r) for r in rows]

    def get_record(self, rid: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT id, ts, user_id, device_id, body, "
                f"{_MODE_OF.format(t='mindpool_records')} AS mode "
                "FROM mindpool_records WHERE id = ?",
                (rid,),
            ).fetchone()
        if r is None:
            return None
        d = _row(r)
        body = blobstore.body_of(d.pop("body"))
        from .ops import citations

        return {
            **body,
            "citations": [{"title": t} for t in citations(str(body.get("answer") or ""))],
            "id": d["id"],
            "user_id": int(d["user_id"]),
            "device_id": d["device_id"],
            "mode": d["mode"],
        }

    def log_record_view(
        self, *, viewer_id: int, owner_id: int, record_id: str, action: str
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_record_views(id, ts, viewer_id, owner_id, record_id, action) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (new_ulid(), now(), viewer_id, owner_id, record_id, action),
            )

    def list_record_views(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mindpool_record_views ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_row(r) for r in rows]

    def purge_records(self, older_than_days: int, mode: str = "work") -> int:
        """Delete one mode's records older than the retention setting."""
        if older_than_days <= 0:
            return 0
        cutoff = now() - older_than_days * 86400
        where = "WHERE ts < ? AND device_id "
        where += "NOT IN" if mode == "work" else "IN"
        where += " (SELECT device_id FROM mindpool_devices WHERE mode = 'personal')"
        if blobstore.active() is not None:
            with self._db.connect() as conn:
                refs = [
                    str(_row(r)["body"])
                    for r in conn.execute(
                        f"SELECT body FROM mindpool_records {where} AND body LIKE ?",
                        (cutoff, '{"$ref"%'),
                    ).fetchall()
                ]
            blobstore.drop(refs)
        with self._db.transaction() as conn:
            cur = conn.execute(f"DELETE FROM mindpool_records {where}", (cutoff,))
            return max(int(getattr(cur, "rowcount", 0) or 0), 0)

    def drop_record_bodies(self, user_id: int) -> int:
        """Delete the stored bodies of one person's records (before their rows go)."""
        with self._db.connect() as conn:
            refs = [
                str(_row(r)["body"])
                for r in conn.execute(
                    "SELECT body FROM mindpool_records WHERE user_id = ? AND body LIKE ?",
                    (user_id, '{"$ref"%'),
                ).fetchall()
            ]
        return blobstore.drop(refs)

    def body_batch(self, inline: bool, limit: int = 200) -> list[tuple[str, int, str]]:
        """Records whose bodies are in the database (``inline``) or in the store."""
        cond = "NOT LIKE" if inline else "LIKE"
        with self._db.connect() as conn:
            return [
                (str(_row(r)["id"]), int(_row(r)["ts"]), str(_row(r)["body"]))
                for r in conn.execute(
                    f"SELECT id, ts, body FROM mindpool_records WHERE body {cond} ? LIMIT ?",
                    ('{"$ref"%', limit),
                ).fetchall()
            ]

    def set_body(self, rid: str, body: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE mindpool_records SET body = ? WHERE id = ?", (body, rid))

    def add_consent(self, *, user_id: int, device_id: str, version: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_consents(id, ts, user_id, device_id, version) "
                "VALUES (?, ?, ?, ?, ?)",
                (new_ulid(), now(), user_id, device_id, version),
            )

    def list_consents(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mindpool_consents ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_row(r) for r in rows]

    # ── Company catalog ───────────────────────────────────────────────────

    def catalog(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = [_row(r) for r in conn.execute("SELECT * FROM mindpool_catalog").fetchall()]
        for r in rows:
            r["required"] = bool(r["required"])
            r["group_ids"] = json.loads(r.get("group_ids") or "[]")
        return rows

    def put_catalog(
        self,
        kind: str,
        ref_id: str,
        required: bool,
        note: str,
        user_id: int,
        group_ids: list[str] | None = None,
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_catalog WHERE kind = ? AND ref_id = ?", (kind, ref_id)
            )
            conn.execute(
                "INSERT INTO mindpool_catalog(kind, ref_id, required, note, updated_at, updated_by, "
                "group_ids) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    kind,
                    ref_id,
                    int(required),
                    note,
                    now(),
                    user_id,
                    json.dumps(group_ids or []),
                ),
            )

    def delete_catalog(self, kind: str, ref_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_catalog WHERE kind = ? AND ref_id = ?", (kind, ref_id)
            )
