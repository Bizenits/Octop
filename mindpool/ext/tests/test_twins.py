"""Digital twins: what is built, what leaves the owner, who gets it."""

from __future__ import annotations

import asyncio
import json

import pytest
from mindpool_ext.server import twins as twins_mod
from mindpool_ext.server.analysis import AnalysisSettings
from mindpool_ext.server.runtime import ServerRuntime
from mindpool_ext.server.twins import TwinError, TwinItem, TwinSettings, clean_items
from test_departments import _server

REPLY = {
    "items": [
        {"kind": "habit", "title": "称呼用您", "content": "邮件里称呼对方用您。"},
        {"kind": "practice", "title": "先写结论", "content": "先写结论，再列数据。"},
        {"kind": "gossip", "title": "x", "content": "y"},
        {"kind": "practice", "title": "", "content": "y"},
    ]
}


@pytest.fixture
def rt(tmp_path, monkeypatch):
    from types import SimpleNamespace

    server = _server(tmp_path, [("g1", "研发部", 1)], {"g1": {2}})
    server.services.user_repo = SimpleNamespace(
        get=lambda uid: SimpleNamespace(username=f"u{uid}", display_name=None, disabled=0)
    )
    server.services.provider_repo = SimpleNamespace(
        list_all=lambda: [SimpleNamespace(name="p", api_key="k")]
    )
    r = ServerRuntime(server)
    r.store.ensure_schema()
    r.departments.store.ensure_schema()
    r.analyzer.store.ensure_schema()
    r.twins.ensure_schema()
    r.dlp.ensure_schema()
    r.dlp.seed()
    r.analyzer.save_settings(AnalysisSettings(provider="p", model="m"), 9)
    r.twins.save_settings(TwinSettings(enabled=True), 9)
    asked = []

    async def fake_model(http, provider, model, text, system):
        asked.append(text)
        return json.dumps(REPLY, ensure_ascii=False), 30

    monkeypatch.setattr(twins_mod, "call_model", fake_model)
    r.asked = asked
    return r


def add_record(rt, uid, rid, ts, question="写周报"):
    rec = {
        "record_id": rid,
        "ts": ts,
        "level": "full",
        "project": {},
        "question": question,
        "answer": "好",
        "outcome": "done",
    }
    rt.store.add_records(user_id=uid, device_id="d", records=[rec])


async def build(rt, uid):
    rt.twins.start_refresh(uid)
    await asyncio.gather(*rt.twins._tasks)


def delivered(rt, uid):
    return {
        entry["ref_id"]: (entry["required"], dict(files)["AGENTS.md"].decode())
        for entry, _, files in rt.twins.catalog_for(uid)
    }


def test_replies_are_checked_and_not_repeated():
    items = clean_items(REPLY, {"先写结论"})
    assert [(i.kind, i.title) for i in items] == [("habit", "称呼用您")]
    assert clean_items({"items": "no"}, set()) == []


def test_built_from_own_records_once(rt):
    add_record(rt, 1, "a", 100)
    add_record(rt, 2, "b", 100, question="别人的问题")
    asyncio.run(build(rt, 1))
    assert len(rt.asked) == 1 and "别人的问题" not in rt.asked[0]
    assert [i["title"] for i in rt.twins.items(1)] == ["称呼用您", "先写结论"]
    assert rt.twins.get(1)["tokens"] == 30
    assert rt.twins.unread_count(1) == 0
    with pytest.raises(TwinError, match="10 分钟"):
        rt.twins.start_refresh(1)
    required, text = delivered(rt, 1)["twin-1"]
    assert required and "称呼用您" in text
    assert delivered(rt, 2) == {}


def test_sharing_waits_for_an_admin_and_keeps_habits_private(rt):
    add_record(rt, 1, "a", 100)
    asyncio.run(build(rt, 1))
    rt.twins.request_share(1)
    assert delivered(rt, 2) == {}
    rt.twins.decide_share(1, True, ["g1"])
    required, text = delivered(rt, 2)["twin-1"]
    assert not required and "先写结论" in text and "称呼用您" not in text
    assert delivered(rt, 3) == {}  # not in the department
    # Later edits reach colleagues only after another approval.
    rt.twins.add_item(1, TwinItem(kind="practice", title="新做法", content="c"))
    assert "新做法" not in delivered(rt, 2)["twin-1"][1]
    rt.twins.request_share(1)
    rt.twins.decide_share(1, False, [])
    assert "新做法" not in delivered(rt, 2)["twin-1"][1]
    rt.twins.stop_share(1)
    assert delivered(rt, 2) == {}


def test_handover_freezes_and_leaves_habits_out(rt):
    add_record(rt, 1, "a", 100)
    asyncio.run(build(rt, 1))
    with pytest.raises(TwinError):
        rt.twins.hand_over(1, 1)
    rt.twins.hand_over(1, 3)
    assert "称呼用您" not in delivered(rt, 3)["twin-1"][1]
    assert delivered(rt, 1) == {}
    with pytest.raises(TwinError, match="冻结"):
        rt.twins.add_item(1, TwinItem(kind="habit", title="t", content="c"))
    rt.twins.unfreeze(1)
    assert delivered(rt, 3) == {} and "twin-1" in delivered(rt, 1)


def test_items_of_others_cannot_be_changed(rt):
    add_record(rt, 1, "a", 100)
    asyncio.run(build(rt, 1))
    add_record(rt, 2, "b", 100)
    asyncio.run(build(rt, 2))
    iid = rt.twins.items(1)[0]["id"]
    assert not rt.twins.update_item(2, iid, title="x")
    assert not rt.twins.delete_item(2, iid)


def test_a_failed_run_can_be_tried_again_at_once(rt, monkeypatch):
    add_record(rt, 1, "a", 100)

    async def broken(*a, **k):
        raise RuntimeError("model returned HTTP 500")

    good = twins_mod.call_model
    monkeypatch.setattr(twins_mod, "call_model", broken)
    asyncio.run(build(rt, 1))
    assert "500" in rt.twins.get(1)["error"] and rt.twins.unread_count(1) == 1
    monkeypatch.setattr(twins_mod, "call_model", good)
    asyncio.run(build(rt, 1))
    assert rt.twins.get(1)["error"] == "" and rt.twins.items(1)


def test_twin_reads_the_best_scored_turns_and_skips_what_the_person_leaves_out(rt):
    for i, q in enumerate(["写周报", "写合同", "闲聊"]):
        add_record(rt, 2, f"t:{i}", 1_800_000_000 + i, question=q)
    ids = [c["record_id"] for c in rt.twins.candidates(2, 0)]
    assert len(ids) == 3
    with rt.server.services.db.transaction() as conn:
        for rid, score in zip(sorted(ids), (5, 2, 4), strict=True):
            conn.execute(
                "INSERT INTO mindpool_assessments(record_id, user_id, ts, task_type, score, "
                "reason, model, assessed_at) VALUES (?, 2, 1, '文档', ?, '', 'm', 1)",
                (rid, score),
            )
    cands = rt.twins.candidates(2, 0)
    assert [c["score"] for c in cands] == [5, 4, 2]
    # A floor leaves out the low ones; the person leaves out one more.
    rt.twins.save_settings(TwinSettings(enabled=True, min_score=4), 9)
    assert [c["question"] for c in rt.twins._unread(2, 0)] == ["写周报", "闲聊"]
    rt.twins.choose(2, cands[0]["record_id"], False)
    assert [c["question"] for c in rt.twins._unread(2, 0)] == ["闲聊"]
    assert rt.twins.unread_count(2) == 1
    rt.twins.choose(2, cands[0]["record_id"], True)
    assert rt.twins.unread_count(2) == 2
