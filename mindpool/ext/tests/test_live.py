"""Live view: running conversations of a work computer, for its owner only (batch 19)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from mindpool_ext.server import live as live_mod
from mindpool_ext.server.live import LiveError
from mindpool_ext.server.store import now
from test_collab import rt  # noqa: F401


def _device(rt, user_id: int, device_id: str, mode: str = "work") -> SimpleNamespace:  # noqa: F811
    with rt.server.services.db.transaction() as conn:
        conn.execute(
            "INSERT INTO mindpool_devices(device_id, user_id, token_hash, name, os, "
            "client_version, instance_id, status, created_at, last_seen_at, mode) "
            "VALUES (?, ?, ?, ?, 'Linux', '1.13.0', ?, 'active', ?, ?, ?)",
            (
                device_id,
                user_id,
                "h-" + device_id,
                "电脑-" + device_id,
                device_id,
                now(),
                now(),
                mode,
            ),
        )
    return rt.store.get_device(device_id)


def _session(tid: str = "thr_1", running: bool = True) -> dict:
    return {
        "thread_id": tid,
        "title": "整理报价",
        "project": "报价",
        "running": running,
        "turns": [
            {
                "question": "把报价表整理一下",
                "answer": "",
                "started_at": 100,
                "ended_at": 110,
                "steps": [
                    {"tool": "read_file", "args": "报价.xlsx", "status": "running", "at": 105}
                ],
            }
        ],
    }


def test_owner_sees_running_conversation_and_others_do_not(rt):  # noqa: F811
    rt.live.ensure_schema()
    pc = _device(rt, 2, "pc1")
    reply = rt.live.push(pc, [_session()])
    assert reply == {"enabled": True, "stop": [], "interval": live_mod.PUSH_INTERVAL}
    mine = rt.live.mine(2)
    assert [c["sharing"] for c in mine["computers"]] == [True]
    [s] = mine["sessions"]
    assert s["running"] and s["device_name"] == "电脑-pc1" and s["project"] == "报价"
    assert s["turns"][0]["steps"][0]["tool"] == "read_file"
    # Someone else sees nothing, and cannot stop it.
    assert rt.live.mine(3)["sessions"] == []
    with pytest.raises(LiveError):
        rt.live.request_stop(3, "pc1", "thr_1")


def test_stop_reaches_the_computer_once(rt):  # noqa: F811
    rt.live.ensure_schema()
    pc = _device(rt, 2, "pc1")
    rt.live.push(pc, [_session()])
    rt.live.request_stop(2, "pc1", "thr_1")
    assert rt.live.mine(2)["sessions"][0]["stopping"] is True
    assert rt.live.push(pc, [_session()])["stop"] == ["thr_1"]
    assert rt.live.push(pc, [_session(running=False)])["stop"] == []
    with pytest.raises(LiveError) as e:
        rt.live.request_stop(2, "pc1", "thr_1")
    assert e.value.code == "not_running"


def test_turning_off_clears_and_stale_snapshots_drop(rt, monkeypatch):  # noqa: F811
    rt.live.ensure_schema()
    pc = _device(rt, 2, "pc1")
    rt.live.push(pc, [_session("a"), _session("b")])
    assert len(rt.live.mine(2)["sessions"]) == 2
    rt.live.push(pc, [])  # the employee turned sharing off
    mine = rt.live.mine(2)
    assert mine["sessions"] == [] and mine["computers"][0]["sharing"] is True
    rt.live.push(pc, [_session("a")])
    later = now() + live_mod.FRESH_SECONDS + 5
    monkeypatch.setattr(live_mod, "now", lambda: later)
    [s] = rt.live.mine(2)["sessions"]
    assert s["running"] is False  # the computer went quiet
    assert rt.live.mine(2)["computers"][0]["sharing"] is False
    with pytest.raises(LiveError) as e:
        rt.live.request_stop(2, "pc1", "a")
    assert e.value.code in ("offline", "not_running")
    monkeypatch.setattr(live_mod, "now", lambda: later + live_mod.KEEP_SECONDS)
    assert rt.live.mine(2)["sessions"] == []


def test_company_switch_and_personal_mode(rt):  # noqa: F811
    rt.live.ensure_schema()
    pc = _device(rt, 2, "pc1")
    body, _ = rt.store.get_policy()
    rt.store.put_policy({**(body or {}), "live_view": False}, 1)
    assert rt.live.push(pc, [_session()])["enabled"] is False
    mine = rt.live.mine(2)
    assert mine["enabled"] is False and mine["sessions"] == []
    home = _device(rt, 2, "home", mode="personal")
    with pytest.raises(LiveError):
        rt.live.push(home, [_session()])


def test_oversized_and_bad_input_are_trimmed(rt):  # noqa: F811
    rt.live.ensure_schema()
    pc = _device(rt, 2, "pc1")
    big = _session()
    big["turns"] = [dict(big["turns"][0], answer="字" * 50_000) for _ in range(9)]
    rt.live.push(pc, [big, {"no": "thread"}])
    [s] = rt.live.mine(2)["sessions"]
    assert len(s["turns"]) == 5 and len(s["turns"][0]["answer"]) == 8000
    with rt.server.services.db.connect() as conn:
        row = conn.execute("SELECT body FROM mindpool_live WHERE thread_id = 'thr_1'").fetchone()
    assert len(dict(row)["body"]) <= live_mod.MAX_BODY
    json.loads(dict(row)["body"])
