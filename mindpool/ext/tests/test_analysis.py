"""Knowledge and capability: prompt batches, reply parsing and profiles."""

from __future__ import annotations

import json

from mindpool_ext.server.analysis import (
    BATCH_RECORDS,
    batches,
    clean_result,
    parse_reply,
    profile,
    record_text,
)
from test_departments import rt  # noqa: F401


def _rec(i: int, **kw: object) -> dict[str, object]:
    return {
        "id": f"d:t:{i}",
        "user_id": 2,
        "ts": 1_800_000_000 + i * 86400,
        "project": {"alias": "P-1", "name": "季度计划"},
        "question": f"问题{i}",
        "answer": "回答",
        "tools": [{"name": "write_file"}],
        "files": [{"path": "a.md", "op": "added", "content": "正文"}],
        **kw,
    }


def test_record_text_and_batches() -> None:
    text = record_text(3, _rec(1, outcome="reverted"))
    assert text.startswith("[#3] 项目：季度计划")
    assert "write_file×1" in text and "a.md（added）" in text and "撤销" in text
    groups = batches([_rec(i) for i in range(BATCH_RECORDS + 5)])
    assert [len(g) for g in groups] == [BATCH_RECORDS, 5]


def test_reply_is_checked_against_the_batch() -> None:
    batch = [_rec(1), _rec(2)]
    reply = (
        "好的：\n```json\n"
        + json.dumps(
            {
                "assessments": [
                    {"n": 1, "task_type": "文档撰写", "score": 4, "reason": "可直接使用"},
                    {"n": 2, "task_type": "不存在的类型", "score": 9, "reason": "x"},
                    {"n": 7, "task_type": "其他", "score": 3, "reason": "越界"},
                ],
                "knowledge": [
                    {
                        "kind": "practice",
                        "title": "先列提纲",
                        "content": "先列提纲再写",
                        "tags": ["写作"],
                        "from": [1, 5],
                    },
                    {"kind": "weird", "title": "x", "content": "y", "from": []},
                    {"title": "", "content": "空标题"},
                ],
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    assessments, items = clean_result(parse_reply(reply), batch)
    assert [(a["record"]["id"], a["score"]) for a in assessments] == [("d:t:1", 4)]
    assert items[0]["sources"] == ["d:t:1"] and items[0]["kind"] == "practice"
    assert items[1]["kind"] == "knowledge" and len(items) == 2


def test_profile_counts_work_and_scores() -> None:
    records = [
        {
            "ts": 1_800_000_000,
            "tokens": 10,
            "outcome": "ok",
            "project_name": "A",
            "body": json.dumps(_rec(1)),
        },
        {
            "ts": 1_800_000_100,
            "tokens": 5,
            "outcome": "reverted",
            "project_name": "A",
            "body": json.dumps(_rec(2)),
        },
    ]
    scores = [
        {
            "record_id": "d:t:1",
            "ts": 1_800_000_000,
            "task_type": "文档撰写",
            "score": 4,
            "reason": "好",
        },
        {
            "record_id": "d:t:2",
            "ts": 1_800_000_100,
            "task_type": "文档撰写",
            "score": 2,
            "reason": "被撤销",
        },
    ]
    p = profile(records, scores, approved=1)
    assert (p["records"], p["active_days"], p["tokens"], p["reverted"]) == (2, 1, 15, 1)
    assert p["avg_score"] == 3.0 and p["task_types"] == {"文档撰写": 2}
    assert p["tools"] == {"write_file": 2} and p["files"] == {"added": 2}
    assert p["recent"][0]["reason"] == "被撤销" and p["knowledge_approved"] == 1


def test_profile_counts_company_knowledge_cited() -> None:
    body = _rec(1, answer="先写结论【公司知识：周报写法】，再列数据【公司知识：周报写法】。")
    p = profile([{"ts": 1_800_000_000, "body": json.dumps(body, ensure_ascii=False)}], [], 0)
    assert p["cited_turns"] == 1
    assert p["cited_titles"] == [{"title": "周报写法", "count": 1}]
    assert profile([{"ts": 1, "body": json.dumps(_rec(2))}], [], 0)["cited_turns"] == 0


def test_knowledge_from_ones_work_used_by_colleagues(rt) -> None:  # noqa: F811
    store = rt.analyzer.store
    store.ensure_schema()
    with rt.server.services.db.transaction() as conn:
        for kid, uid, status in (
            ("k1", 1, "approved"),
            ("k2", 1, "pending"),
            ("k3", 2, "approved"),
        ):
            conn.execute(
                "INSERT INTO mindpool_knowledge(id, kind, title, content, user_id, status, "
                "created_at) VALUES (?, 'practice', ?, 'x', ?, ?, 1)",
                (kid, f"标题{kid}", uid, status),
            )
    log = rt.knowledge_log
    log.add(user_id=2, via="work", action="read", items=["k1"], found=True)
    log.add(user_id=3, via="work", action="search", items=["k1", "k3"], found=True)
    log.add(user_id=1, via="work", action="read", items=["k1"], found=True)  # their own
    log.add(user_id=3, via="work", action="read", items=["k2"], found=True)  # not adopted
    use = store.knowledge_use(1, 0)
    assert (use["reused"], use["reused_by"]) == (2, 2)
    assert use["reused_items"] == [{"title": "标题k1", "count": 2}]
    assert store.knowledge_use(5, 0) == {"reused": 0, "reused_by": 0, "reused_items": []}
