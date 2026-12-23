"""Live view on the work computer: what it sends, and stopping a turn (batch 19)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from mindpool_ext.client import live as live_mod
from mindpool_ext.client.projects import Project


class _Db:
    def __init__(self, path: Path) -> None:
        self.path = path
        with self.connect() as c:
            c.execute(
                "CREATE TABLE threads (thread_id TEXT PRIMARY KEY, agent_id TEXT, title TEXT)"
            )
            c.execute(
                "CREATE TABLE thread_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "thread_id TEXT, seq INTEGER, message_id TEXT, role TEXT, "
                "message_json TEXT, created_at INTEGER)"
            )

    @contextlib.contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def thread(self, tid: str, agent: str, title: str) -> None:
        with self.connect() as c:
            c.execute("INSERT INTO threads VALUES (?, ?, ?)", (tid, agent, title))

    def add(self, tid: str, role: str, data: dict[str, Any], at: int) -> None:
        with self.connect() as c:
            c.execute(
                "INSERT INTO thread_messages(thread_id, seq, message_id, role, message_json, "
                "created_at) VALUES (?, 0, ?, ?, ?, ?)",
                (tid, f"m{at}", role, json.dumps({"type": role, "data": data}), at),
            )


class _Lock:
    def __init__(self, held: bool) -> None:
        self.held = held

    def locked(self) -> bool:
        return self.held


def _server(db: _Db, active: set[str], cancelled: list[tuple[str, str]], cron: bool = True) -> Any:
    hub = SimpleNamespace(is_turn_active=lambda tid: tid in active)
    registry = SimpleNamespace(
        _thread_execution_locks={("agent_q", "thr_cron"): _Lock(True)} if cron else {},
        cancel_stream=lambda a, t: cancelled.append((a, t)),
    )
    gateway = SimpleNamespace(ws_hub=hub)
    return SimpleNamespace(
        services=SimpleNamespace(db=db),
        app_runtime=SimpleNamespace(gateway=gateway, agent_registry=registry),
    )


def test_snapshot_has_recent_conversations_redacted(tmp_path, monkeypatch):
    monkeypatch.setattr(
        live_mod,
        "load_projects",
        lambda: [Project("p1", "报价", str(tmp_path), "agent_q", "P-1", 0)],
    )
    db = _Db(tmp_path / "t.db")
    db.thread("thr_now", "agent_q", "整理报价")
    db.thread("thr_cron", "agent_q", "每日汇总")
    db.thread("thr_old", "agent_x", "上周的")
    t = 10_000
    db.add("thr_old", "human", {"content": "很早的问题"}, t - 3600)
    db.add("thr_now", "human", {"content": "把报价整理一下，卡号 4111 1111 1111 1111"}, t - 20)
    db.add(
        "thr_now",
        "ai",
        {"content": "", "tool_calls": [{"id": "c1", "name": "read_file", "args": {"p": "a.xlsx"}}]},
        t - 10,
    )
    db.add("thr_cron", "human", {"content": "汇总今天的邮件"}, t - 5)
    sessions = live_mod.snapshot(_server(db, {"thr_now"}, []), [], now=t)
    assert [s["thread_id"] for s in sessions] == ["thr_cron", "thr_now"]
    by_id = {s["thread_id"]: s for s in sessions}
    now_s = by_id["thr_now"]
    assert now_s["running"] and now_s["project"] == "报价" and now_s["title"] == "整理报价"
    assert "4111" not in now_s["turns"][0]["question"]
    assert now_s["turns"][0]["steps"][0]["tool"] == "read_file"
    assert by_id["thr_cron"]["running"]  # held by its execution lock (e.g. a scheduled task)


def test_stop_request_cancels_the_turn(tmp_path, monkeypatch):
    db = _Db(tmp_path / "t.db")
    db.thread("thr_now", "agent_q", "整理报价")
    db.add("thr_now", "human", {"content": "开始"}, 9_990)
    cancelled: list[tuple[str, str]] = []
    server = _server(db, {"thr_now"}, cancelled, cron=False)
    monkeypatch.setattr(live_mod, "load_projects", lambda: [])
    monkeypatch.setattr(live_mod.time, "time", lambda: 10_000)
    saved: list[Any] = []
    monkeypatch.setattr(live_mod, "save_state", saved.append)
    sent: list[dict[str, Any]] = []

    class _Http:
        async def post(self, url: str, json: dict[str, Any], headers: dict[str, str]) -> Any:
            sent.append(json)
            stop = ["thr_now"] if len(sent) == 1 else []
            return SimpleNamespace(status_code=200, json=lambda: {"stop": stop, "interval": 3})

    state = SimpleNamespace(
        device_token="d", locked=False, notice_pending=False, live_share=False,
        bundle={"live_view": True, "redact_patterns": []},
    )  # fmt: skip
    rt = SimpleNamespace(
        state=state, mode="work", server=server, _http=_Http(), server_url="https://s",
        _auth=lambda: {},
    )  # fmt: skip
    share = live_mod.LiveShare(rt)
    assert share.allowed() and not share.active()
    assert asyncio.run(share.tick()) == live_mod.IDLE_INTERVAL and not sent
    share.set_enabled(True)
    asyncio.run(share.tick())
    assert sent[0]["sessions"][0]["thread_id"] == "thr_now"
    assert "agent_id" not in sent[0]["sessions"][0]
    assert cancelled == [("agent_q", "thr_now")]
    # Unchanged and not yet due: nothing sent.
    asyncio.run(share.tick())
    asyncio.run(share.tick())
    assert len(sent) == 2
    # Turned off: one empty push, then quiet.
    share.set_enabled(False)
    asyncio.run(share.tick())
    assert sent[-1] == {"sessions": []}
    asyncio.run(share.tick())
    assert len(sent) == 3


@pytest.mark.parametrize("bundle", [{}, {"live_view": False}])
def test_not_allowed_without_the_company_switch(bundle):
    state = SimpleNamespace(
        device_token="d", locked=False, notice_pending=False, live_share=True, bundle=bundle
    )
    share = live_mod.LiveShare(SimpleNamespace(state=state, mode="work"))
    assert not share.allowed() and not share.active()


def test_tap_follows_a_running_turn_before_it_is_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(live_mod, "load_projects", lambda: [])
    db = _Db(tmp_path / "t.db")
    db.thread("thr_live", "agent_q", "长任务")
    on = {"v": True}
    tap = live_mod.TurnTap(lambda: on["v"])
    frames = [
        {"type": "turn.started"},
        {"type": "user", "content": "跑一下脚本，密码=hunter2"},
        {"type": "tool_call_chunk", "id": "c1", "name": "execute", "args": '{"command":'},
        {"type": "tool_call_chunk", "args": '"sleep 40"}'},
        {"type": "token", "content": "正在"},
        {"type": "token", "content": "执行"},
    ]
    for f in frames:
        tap.see("thr_live", f, at=10_000)
    server = _server(db, set(), [], cron=False)
    [s] = live_mod.snapshot(server, [], now=10_005, tap=tap)
    assert s["running"] and s["title"] == "长任务"
    [turn] = s["turns"]
    assert "hunter2" not in turn["question"]
    assert turn["steps"] == [
        {"tool": "execute", "args": '{"command":"sleep 40"}', "status": "running", "at": 10_000}
    ]
    assert turn["answer"] == "正在执行"
    # The result and the end arrive; once the turn is stored it is not shown twice.
    tap.see(
        "thr_live",
        {"type": "tool_result", "messages": [{"tool_call_id": "c1", "status": "success"}]},
        at=10_040,
    )
    tap.see("thr_live", {"type": "done"}, at=10_041)
    [s] = live_mod.snapshot(server, [], now=10_042, tap=tap)
    assert not s["running"] and s["turns"][0]["steps"][0]["status"] == "done"
    db.add("thr_live", "human", {"content": "跑一下脚本，密码=hunter2"}, 10_000)
    db.add("thr_live", "ai", {"content": "正在执行"}, 10_041)
    [s] = live_mod.snapshot(server, [], now=10_043, tap=tap)
    assert len(s["turns"]) == 1
    # Not sharing: nothing is kept.
    on["v"] = False
    tap.clear()
    tap.see("thr_x", {"type": "turn.started"})
    assert tap.threads == {}


def test_tap_wraps_the_hub_once(tmp_path):
    seen: list[tuple[str, dict]] = []

    class Hub:
        async def push_to_thread(self, thread_id: str, frame: dict) -> None:
            seen.append((thread_id, frame))

    hub = Hub()
    server = SimpleNamespace(app_runtime=SimpleNamespace(gateway=SimpleNamespace(ws_hub=hub)))
    tap = live_mod.TurnTap(lambda: True)
    tap.install(server)
    tap.install(server)
    asyncio.run(hub.push_to_thread("t1", {"type": "user", "content": "你好"}))
    assert seen == [("t1", {"type": "user", "content": "你好"})]
    assert tap.threads["t1"]["turns"][0]["question"] == "你好"
