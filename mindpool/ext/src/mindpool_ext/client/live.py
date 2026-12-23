"""Live view on the work computer: send the conversations that moved in the last few
minutes to the company server, so the employee can follow them (and stop a running
turn) from the company web page on another device.

Off until the employee turns it on here, and only in work mode where the company
allows it. Each push replaces the last one on the server; nothing is queued. Text goes
through the same redaction as work records.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
from typing import Any

import httpx

from ..records_shape import Redactor
from .projects import load_projects
from .records import timeline_turns
from .state import save_state

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 600
MAX_ROWS = 800
MAX_THREADS = 10
INTERVAL = 3.0
IDLE_INTERVAL = 5.0
HEARTBEAT_SECONDS = 15.0


def turn_running(server: Any, agent_id: str, thread_id: str) -> bool:
    """Whether a turn of this conversation is in flight on this instance."""
    runtime = getattr(server, "app_runtime", None)
    hub = getattr(getattr(runtime, "gateway", None), "ws_hub", None)
    with contextlib.suppress(Exception):
        if hub is not None and hub.is_turn_active(thread_id):
            return True
    registry = getattr(runtime, "agent_registry", None)
    locks = getattr(registry, "_thread_execution_locks", None) or {}
    lock = locks.get((agent_id, thread_id)) if isinstance(locks, dict) else None
    return bool(lock is not None and lock.locked())


def cancel_turn(server: Any, agent_id: str, thread_id: str) -> None:
    """Stop the turn in flight, the way the conversation's own Stop button does."""
    runtime = server.app_runtime
    gateway = runtime.gateway
    steer = getattr(gateway, "steer", None)
    if steer is not None:
        with contextlib.suppress(Exception):
            steer.mark_cancelling(thread_id)
        with contextlib.suppress(Exception):
            steer.discard(thread_id, reason="turn_cancelled")
    mark = getattr(getattr(gateway, "processor", None), "mark_turn_stopped", None)
    if callable(mark):
        mark(thread_id)
    runtime.agent_registry.cancel_stream(agent_id, thread_id)
    cancel = getattr(getattr(gateway, "session_executions", None), "cancel", None)
    if callable(cancel):
        cancel(thread_id)


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(c.get("text") or "") if isinstance(c, dict) else str(c) for c in content)
    return ""


class TurnTap:
    """What the conversations on this instance are doing right now.

    Upstream writes a turn into ``thread_messages`` only when it ends, so a running
    turn is followed through the frames the chat socket hub sends for it (the user's
    question, streamed text, tool calls and their results). Only kept while the
    employee shares, for the last few turns of each conversation.
    """

    def __init__(self, active: Any) -> None:
        self._active = active
        self.threads: dict[str, dict[str, Any]] = {}
        self.installed = False

    def install(self, server: Any) -> None:
        hub = getattr(
            getattr(getattr(server, "app_runtime", None), "gateway", None), "ws_hub", None
        )
        push = getattr(hub, "push_to_thread", None)
        if hub is None or push is None or getattr(push, "_mindpool_live", False):
            self.installed = hub is not None
            return

        async def push_to_thread(thread_id: str, frame: dict[str, Any]) -> None:
            with contextlib.suppress(Exception):
                self.see(str(thread_id), frame)
            await push(thread_id, frame)

        push_to_thread._mindpool_live = True  # type: ignore[attr-defined]
        hub.push_to_thread = push_to_thread
        self.installed = True

    def see(self, thread_id: str, frame: Any, at: float | None = None) -> None:
        if not isinstance(frame, dict) or not thread_id or not self._active():
            return
        t = int(at if at is not None else time.time())
        kind = str(frame.get("type") or "")
        th = self.threads.setdefault(thread_id, {"turns": [], "agent_id": "", "updated": t})
        th["updated"] = t
        if frame.get("agent_id"):
            th["agent_id"] = str(frame["agent_id"])
        turns: list[dict[str, Any]] = th["turns"]
        if kind == "turn.started" or (kind == "user" and not (turns and turns[-1]["running"])):
            turns.append(
                {
                    "question": "",
                    "answer": "",
                    "steps": [],
                    "started_at": t,
                    "ended_at": t,
                    "running": True,
                }
            )
            del turns[:-3]
        if not turns:
            return
        cur = turns[-1]
        cur["ended_at"] = t
        if kind == "user":
            cur["question"] = _text(frame.get("content"))[:2000]
        elif kind == "token":
            cur["answer"] = (cur["answer"] + _text(frame.get("content")))[-8000:]
        elif kind == "tool_call_chunk":
            cid = str(frame.get("id") or "")
            step = next((st for st in cur["steps"] if cid and st["id"] == cid), None)
            if step is None and (cid or not cur["steps"]):
                cur["steps"].append(
                    {
                        "id": cid,
                        "tool": str(frame.get("name") or ""),
                        "args": "",
                        "status": "running",
                        "at": t,
                    }
                )
                del cur["steps"][:-40]
                step = cur["steps"][-1]
            elif step is None:
                step = cur["steps"][-1]
            if frame.get("name") and not step["tool"]:
                step["tool"] = str(frame["name"])
            step["args"] = (step["args"] + str(frame.get("args") or ""))[:300]
        elif kind == "tool_result":
            for m in frame.get("messages") or []:
                if not isinstance(m, dict):
                    continue
                cid = str(m.get("tool_call_id") or "")
                for st in cur["steps"]:
                    if st["id"] == cid:
                        st["status"] = "error" if str(m.get("status") or "") == "error" else "done"
        elif kind == "hitl_required":
            for st in cur["steps"]:
                if st["status"] == "running":
                    st["status"] = "waiting"
        elif kind in ("done", "error", "turn.ended"):
            cur["running"] = False
            for st in cur["steps"]:
                if st["status"] in ("running", "waiting"):
                    st["status"] = "error" if kind == "error" else "done"

    def recent(self, since: int) -> dict[str, dict[str, Any]]:
        for tid in [k for k, v in self.threads.items() if v["updated"] < since]:
            del self.threads[tid]
        return self.threads

    def clear(self) -> None:
        self.threads.clear()


def _locked_threads(server: Any) -> list[tuple[str, str]]:
    """(agent, thread) pairs whose turn holds the execution lock right now."""
    registry = getattr(getattr(server, "app_runtime", None), "agent_registry", None)
    locks = getattr(registry, "_thread_execution_locks", None)
    if not isinstance(locks, dict):
        return []
    return [k for k, v in list(locks.items()) if getattr(v, "locked", lambda: False)()]


def snapshot(
    server: Any,
    redact_patterns: list[str],
    now: float | None = None,
    tap: TurnTap | None = None,
) -> list[dict[str, Any]]:
    """Conversations that moved in the last ten minutes, newest first."""
    t = int(now if now is not None else time.time())
    since = t - WINDOW_SECONDS
    live = tap.recent(since) if tap is not None else {}
    held = {tid: agent for agent, tid in _locked_threads(server)}
    db = server.services.db
    with db.connect() as conn:
        recent = {
            str(r["thread_id"]): dict(r)
            for r in conn.execute(
                "SELECT m.thread_id, MAX(m.created_at) AS last FROM thread_messages m "
                "WHERE m.created_at >= ? GROUP BY m.thread_id",
                (since,),
            ).fetchall()
        }
        ids = set(recent) | set(live) | set(held)
        last = {tid: int((recent.get(tid) or {}).get("last") or 0) for tid in ids}
        for tid, th in live.items():
            last[tid] = max(last[tid], int(th["updated"]))
        for tid in held:
            last[tid] = max(last[tid], t)
        order = sorted(ids, key=lambda x: last[x], reverse=True)[:MAX_THREADS]
        meta: dict[str, dict[str, Any]] = {}
        rows: list[dict[str, Any]] = []
        for tid in order:
            row = conn.execute(
                "SELECT agent_id, title FROM threads WHERE thread_id = ?", (tid,)
            ).fetchone()
            meta[tid] = dict(row) if row else {}
            got = [
                dict(x)
                for x in conn.execute(
                    "SELECT id, thread_id, role, message_id, created_at, message_json "
                    "FROM thread_messages WHERE thread_id = ? ORDER BY id DESC LIMIT ?",
                    (tid, MAX_ROWS // MAX_THREADS),
                ).fetchall()
            ]
            got.reverse()
            rows.extend(got)
    projects = {p.agent_id: p.name for p in load_projects()}
    by_thread: dict[str, list[dict[str, Any]]] = {}
    for turn in timeline_turns(rows, question_cap=2000, answer_cap=8000, args_cap=300):
        by_thread.setdefault(turn["thread_id"], []).append(turn)
    redactor = Redactor(redact_patterns)
    out = []
    for tid in order:
        agent_id = str(
            meta[tid].get("agent_id")
            or (live.get(tid) or {}).get("agent_id")
            or held.get(tid)
            or ""
        )
        turns = [{k: v for k, v in x.items() if k != "thread_id"} for x in by_thread.get(tid, [])]
        running = turn_running(server, agent_id, tid) or tid in held
        for x in (live.get(tid) or {}).get("turns", []):
            stored = any(y["question"] == x["question"] for y in turns[-2:])
            if x["running"] or not stored:
                turns.append({k: v for k, v in x.items() if k != "running"})
            running = running or x["running"]
        turns = turns[-3:]
        for turn in turns:
            turn["question"] = redactor.text(turn["question"])
            turn["answer"] = redactor.text(turn["answer"])
            turn["steps"] = [
                {k: v for k, v in st.items() if k != "id"} | {"args": redactor.text(st["args"])}
                for st in turn["steps"]
            ]
        out.append(
            {
                "thread_id": tid,
                "title": redactor.text(str(meta[tid].get("title") or "")),
                "project": projects.get(agent_id, ""),
                "running": running,
                "turns": turns,
                "agent_id": agent_id,
            }
        )
    return out


class LiveShare:
    """Pushes snapshots while the employee has the live view on."""

    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._task: asyncio.Task[None] | None = None
        self._last_hash = ""
        self._last_push = 0.0
        self._was_on = False
        self.last_error = ""
        self.last_push_at = 0
        self.tap = TurnTap(self.active)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="mindpool-live")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None

    def allowed(self) -> bool:
        st = self.rt.state
        bundle = st.bundle or {}
        return (
            self.rt.mode == "work"
            and bool(st.device_token)
            and not st.locked
            and not st.notice_pending
            and bool(bundle.get("live_view", False))
        )

    def active(self) -> bool:
        return self.allowed() and bool(self.rt.state.live_share)

    def view(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed(),
            "enabled": bool(self.rt.state.live_share),
            "last_push_at": self.last_push_at,
            "last_error": self.last_error,
        }

    def set_enabled(self, on: bool) -> None:
        self.rt.state.live_share = bool(on)
        save_state(self.rt.state)
        self._last_hash = ""

    async def _loop(self) -> None:
        while True:
            delay = IDLE_INTERVAL
            try:
                delay = await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("mindpool live view push failed")
            await asyncio.sleep(delay)

    async def tick(self) -> float:
        on = self.active()
        if not self.tap.installed:
            self.tap.install(self.rt.server)
        if not on:
            self.tap.clear()
        if not on and not self._was_on:
            return IDLE_INTERVAL
        sessions: list[dict[str, Any]] = []
        if on:
            bundle = self.rt.state.bundle or {}
            sessions = await asyncio.to_thread(
                snapshot,
                self.rt.server,
                list(bundle.get("redact_patterns") or []),
                None,
                self.tap,
            )
        agents = {s["thread_id"]: s.pop("agent_id") for s in sessions}
        digest = hashlib.sha256(
            json.dumps(sessions, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        due = time.monotonic() - self._last_push >= HEARTBEAT_SECONDS
        if digest == self._last_hash and not due and on:
            return INTERVAL
        reply = await self._send(sessions)
        if reply is None:
            return IDLE_INTERVAL
        self._was_on = on
        self._last_hash = digest
        self._last_push = time.monotonic()
        self.last_push_at = int(time.time())
        for tid in reply.get("stop") or []:
            agent_id = agents.get(str(tid))
            if agent_id:
                with contextlib.suppress(Exception):
                    cancel_turn(self.rt.server, agent_id, str(tid))
                    self._last_hash = ""
        return float(reply.get("interval") or INTERVAL) if on else IDLE_INTERVAL

    async def _send(self, sessions: list[dict[str, Any]]) -> dict[str, Any] | None:
        http = self.rt._http
        if http is None or not self.rt.server_url:
            return None
        try:
            resp = await http.post(
                f"{self.rt.server_url}/api/mindpool/device/live",
                json={"sessions": sessions},
                headers=self.rt._auth(),
            )
        except httpx.HTTPError as exc:
            self.last_error = f"连不上公司服务器：{type(exc).__name__}"
            return None
        if resp.status_code == 404:
            self.last_error = "公司服务器的版本还不支持实时查看"
            return None
        if resp.status_code >= 400:
            self.last_error = f"公司服务器拒绝了（{resp.status_code}）"
            return None
        self.last_error = ""
        data = resp.json()
        return data if isinstance(data, dict) else {}
