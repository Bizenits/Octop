"""Adopted company knowledge matched by meaning as well as by words (batch 18)."""

from __future__ import annotations

import asyncio

from mindpool_ext.server.company_knowledge import cosine, fuse
from test_departments import rt  # noqa: F401

ITEMS = [
    ("k1", "报销流程", "出差回来五个工作日内在系统里提交发票和行程单。"),
    ("k2", "周报写法", "先写结论，再列数据和下周计划。"),
    ("k3", "客户回访", "成交后一周内电话回访，记下满意度。"),
]
# Pretend meaning: each item points one way; the query about travel costs points at k1.
VEC = {"k1": [1.0, 0.0, 0.0], "k2": [0.0, 1.0, 0.0], "k3": [0.0, 0.0, 1.0]}


def _setup(rt, monkeypatch):  # noqa: F811
    rt.analyzer.store.ensure_schema()
    rt.knowledge.ensure_schema()
    with rt.server.services.db.transaction() as conn:
        for kid, title, content in ITEMS:
            conn.execute(
                "INSERT INTO mindpool_knowledge(id, kind, title, content, user_id, status, "
                "created_at) VALUES (?, 'practice', ?, ?, 1, 'approved', 1)",
                (kid, title, content),
            )
    calls: list[list[str]] = []

    def embed(texts):
        calls.append(texts)
        out = []
        for t in texts:
            if "差旅" in t or "报销" in t:
                out.append([0.9, 0.1, 0.0])
            elif "周报" in t:
                out.append(VEC["k2"])
            elif "回访" in t:
                out.append(VEC["k3"])
            else:
                out.append([0.0, 0.0, 0.0])
        return out

    async def no_bases(user_id, query, k):
        return ""

    monkeypatch.setattr(rt.knowledge, "_passages", no_bases)
    monkeypatch.setattr(rt.knowledge, "_embed", embed)
    monkeypatch.setattr(rt.knowledge, "_embedding_ready", lambda: "remote:1:fake")
    rt.knowledge_log.ensure_schema()
    return calls


def test_cosine_and_fusion():
    assert round(cosine([1, 0], [1, 0]), 3) == 1.0 and cosine([1, 0], [0, 1]) == 0.0
    assert cosine([], []) == 0.0 and cosine([1, 0], [1, 0, 0]) == 0.0
    a, b, c = ({"id": x} for x in "abc")
    # Found by both ranks first; one found only by meaning needs to be close enough.
    assert [i["id"] for i in fuse([a, b], [(0.9, b), (0.8, c)], 3, 0.5)] == ["b", "a", "c"]
    assert [i["id"] for i in fuse([a], [(0.9, b), (0.4, c)], 3, 0.5)] == ["a", "b"]
    assert [i["id"] for i in fuse([], [(0.9, b), (0.7, c)], 3, 0.5)] == ["b"]


def test_search_finds_by_meaning_and_falls_back(rt, monkeypatch):  # noqa: F811
    calls = _setup(rt, monkeypatch)
    # "差旅费怎么报" shares no words with "报销流程…发票…行程单" beyond one character.
    out = asyncio.run(rt.knowledge.search(1, "差旅费用怎么弄", via="work"))
    assert "报销流程" in out and "周报写法" not in out
    assert rt.knowledge.semantic_status() == {"ready": True, "items": 3, "indexed": 3}
    # Vectors are kept: the next search only embeds the question.
    calls.clear()
    asyncio.run(rt.knowledge.search(1, "回访客户", via="work"))
    assert calls == [["回访客户"]]
    # Changed text: embedded again.
    with rt.server.services.db.transaction() as conn:
        conn.execute("UPDATE mindpool_knowledge SET content = '电话回访两次' WHERE id = 'k3'")
    assert rt.knowledge.index_vectors()["embedded"] == 1
    # Off, or the embedding failing: words only, still answers.
    monkeypatch.setattr(rt.knowledge, "_embedding_ready", lambda: "")
    assert "公司知识库里没有找到" in asyncio.run(_words_only(rt))

    def broken(texts):
        raise RuntimeError("down")

    monkeypatch.setattr(rt.knowledge, "_embedding_ready", lambda: "remote:1:fake")
    monkeypatch.setattr(rt.knowledge, "_embed", broken)
    assert "周报写法" in asyncio.run(rt.knowledge.search(1, "周报怎么写", via="work"))


async def _words_only(rt):  # noqa: F811
    return await rt.knowledge.search(1, "差旅费用怎么弄", via="work")
