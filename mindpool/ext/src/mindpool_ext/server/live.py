"""Running conversations of an employee's work computers, shown to that employee.

The work instance on the employee's computer pushes a snapshot of its conversations
that moved in the last few minutes (questions, steps, answers so far) every few
seconds while the employee has turned this on. The server keeps only the newest
snapshot per conversation, shows it to the same employee on the web page, and drops
it once the computer stops sending. Nobody else can read it: there is no admin
route, and deleting the employee's data removes it.

From the web page the employee can also ask a running turn to stop; the computer
picks the request up with its next push.
"""

from __future__ import annotations

import json
from typing import Any

from .store import now

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_live (
        device_id  TEXT NOT NULL,
        thread_id  TEXT NOT NULL,
        user_id    BIGINT NOT NULL,
        running    INTEGER NOT NULL DEFAULT 0,
        body       TEXT NOT NULL,
        updated_at BIGINT NOT NULL,
        PRIMARY KEY (device_id, thread_id)
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_live_stops (
        device_id    TEXT NOT NULL,
        thread_id    TEXT NOT NULL,
        user_id      BIGINT NOT NULL,
        requested_at BIGINT NOT NULL,
        PRIMARY KEY (device_id, thread_id)
    )""",
)
# A snapshot older than this is no longer shown (the computer went quiet or offline).
KEEP_SECONDS = 600
# The computer counts as connected while it pushed within this many seconds.
FRESH_SECONDS = 30
# Stop requests the computer did not pick up are dropped after this.
STOP_SECONDS = 120
MAX_SESSIONS = 20
MAX_BODY = 200_000
PUSH_INTERVAL = 3


class LiveError(Exception):
    def __init__(self, message: str, code: str = "live_error", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _clean_session(s: dict[str, Any]) -> dict[str, Any] | None:
    tid = str(s.get("thread_id") or "")[:200]
    if not tid:
        return None
    turns = []
    for t in (s.get("turns") or [])[-5:]:
        if not isinstance(t, dict):
            continue
        steps = []
        for st in (t.get("steps") or [])[-40:]:
            if not isinstance(st, dict):
                continue
            steps.append(
                {
                    "tool": str(st.get("tool") or "")[:100],
                    "args": str(st.get("args") or "")[:300],
                    "status": str(st.get("status") or "")[:20],
                    "at": int(st.get("at") or 0),
                }
            )
        turns.append(
            {
                "question": str(t.get("question") or "")[:2000],
                "answer": str(t.get("answer") or "")[:8000],
                "steps": steps,
                "started_at": int(t.get("started_at") or 0),
                "ended_at": int(t.get("ended_at") or 0),
            }
        )
    return {
        "thread_id": tid,
        "title": str(s.get("title") or "")[:200],
        "project": str(s.get("project") or "")[:200],
        "running": bool(s.get("running")),
        "turns": turns,
    }


class Live:
    def __init__(self, rt: Any) -> None:
        self.rt = rt

    @property
    def _db(self) -> Any:
        return self.rt.server.services.db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def enabled_for(self, user_id: int) -> bool:
        policy, _, _ = self.rt.policy_for(user_id, "work")
        return bool(getattr(policy, "live_view", True))

    def push(self, device: Any, sessions: list[dict[str, Any]]) -> dict[str, Any]:
        """Replace this computer's snapshot; return the stops it should carry out."""
        if device.mode != "work":
            raise LiveError("只有工作模式可以在网页上查看", "wrong_mode", 409)
        if not self.enabled_for(device.user_id):
            self.clear_device(device.device_id)
            return {"enabled": False, "stop": [], "interval": PUSH_INTERVAL}
        cleaned = [c for c in (_clean_session(s) for s in sessions[:MAX_SESSIONS]) if c]
        t = now()
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_live WHERE device_id = ?", (device.device_id,))
            for c in cleaned:
                body = json.dumps(c, ensure_ascii=False)
                if len(body) > MAX_BODY:
                    c["turns"] = c["turns"][-1:]
                    body = json.dumps(c, ensure_ascii=False)
                conn.execute(
                    "INSERT INTO mindpool_live(device_id, thread_id, user_id, running, body, "
                    "updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (device.device_id, c["thread_id"], device.user_id, int(c["running"]), body, t),
                )
            if not cleaned:
                # Keep one empty row so the page can tell the computer is connected.
                conn.execute(
                    "INSERT INTO mindpool_live(device_id, thread_id, user_id, running, body, "
                    "updated_at) VALUES (?, '', ?, 0, '{}', ?)",
                    (device.device_id, device.user_id, t),
                )
            conn.execute("DELETE FROM mindpool_live WHERE updated_at < ?", (t - KEEP_SECONDS,))
            conn.execute(
                "DELETE FROM mindpool_live_stops WHERE requested_at < ?", (t - STOP_SECONDS,)
            )
            stops = [
                str(dict(r)["thread_id"])
                for r in conn.execute(
                    "SELECT thread_id FROM mindpool_live_stops WHERE device_id = ?",
                    (device.device_id,),
                ).fetchall()
            ]
            conn.execute("DELETE FROM mindpool_live_stops WHERE device_id = ?", (device.device_id,))
        return {"enabled": True, "stop": stops, "interval": PUSH_INTERVAL}

    def clear_device(self, device_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_live WHERE device_id = ?", (device_id,))
            conn.execute("DELETE FROM mindpool_live_stops WHERE device_id = ?", (device_id,))

    def mine(self, user_id: int) -> dict[str, Any]:
        """This person's work computers and their recent conversations, newest first."""
        t = now()
        devices = {
            d.device_id: d
            for d in self.rt.store.list_devices(user_id)
            if d.status == "active" and d.mode == "work"
        }
        with self._db.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT device_id, thread_id, running, body, updated_at FROM mindpool_live "
                    "WHERE user_id = ? AND updated_at >= ?",
                    (user_id, t - KEEP_SECONDS),
                ).fetchall()
            ]
            pending = {
                (str(dict(r)["device_id"]), str(dict(r)["thread_id"]))
                for r in conn.execute(
                    "SELECT device_id, thread_id FROM mindpool_live_stops WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            }
        seen: dict[str, int] = {}
        sessions = []
        for r in rows:
            dev = devices.get(str(r["device_id"]))
            if dev is None:
                continue
            seen[dev.device_id] = max(seen.get(dev.device_id, 0), int(r["updated_at"]))
            if not r["thread_id"]:
                continue
            body = json.loads(str(r["body"]) or "{}")
            fresh = t - int(r["updated_at"]) <= FRESH_SECONDS
            body.update(
                {
                    "device_id": dev.device_id,
                    "device_name": dev.name,
                    "running": bool(r["running"]) and fresh,
                    "updated_at": int(r["updated_at"]),
                    "stopping": (dev.device_id, str(r["thread_id"])) in pending,
                }
            )
            sessions.append(body)
        sessions.sort(
            key=lambda s: (s["running"], max([x["ended_at"] for x in s["turns"]] or [0])),
            reverse=True,
        )
        return {
            "enabled": self.enabled_for(user_id),
            "computers": [
                {
                    "device_id": d.device_id,
                    "name": d.name,
                    "sharing": t - seen.get(d.device_id, 0) <= FRESH_SECONDS,
                    "last_push_at": seen.get(d.device_id, 0),
                }
                for d in devices.values()
            ],
            "sessions": sessions,
            "now": t,
        }

    def request_stop(self, user_id: int, device_id: str, thread_id: str) -> None:
        dev = self.rt.store.get_device(device_id)
        if dev is None or dev.user_id != user_id or dev.status != "active":
            raise LiveError("找不到这台电脑", "not_found", 404)
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT running, updated_at FROM mindpool_live WHERE device_id = ? AND thread_id = ?",
                (device_id, thread_id),
            ).fetchone()
        if row is None or not int(dict(row)["running"]):
            raise LiveError("这段对话已经不在进行中", "not_running", 409)
        if now() - int(dict(row)["updated_at"]) > FRESH_SECONDS:
            raise LiveError("这台电脑暂时没有连上公司，停不下来", "offline", 409)
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_live_stops WHERE device_id = ? AND thread_id = ?",
                (device_id, thread_id),
            )
            conn.execute(
                "INSERT INTO mindpool_live_stops(device_id, thread_id, user_id, requested_at) "
                "VALUES (?, ?, ?, ?)",
                (device_id, thread_id, user_id, now()),
            )
