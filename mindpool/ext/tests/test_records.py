"""Work records: redaction, levels, and turning thread rows into records."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mindpool_ext.client import records as rec_mod
from mindpool_ext.client.projects import Project
from mindpool_ext.records_shape import Redactor, shape_record


def test_redactor_masks_secrets_and_ids() -> None:
    r = Redactor([r"PROJ-\d{4}"])
    text = (
        "key sk-abcdefghijklmnopqrstuv password=hunter2xx 身份证 11010519491231002X "
        "卡 4111 1111 1111 1111 编号 PROJ-1234 普通数字 1234567890123"
    )
    out = r.text(text)
    assert "sk-abc" not in out
    assert "hunter2xx" not in out and "password=[已脱敏:password]" in out
    assert "11010519491231002X" not in out
    assert "4111" not in out
    assert "PROJ-1234" not in out
    assert "1234567890123" in out  # fails the card checksum, kept
    assert r.count == 5


def test_bad_company_pattern_is_skipped() -> None:
    assert Redactor(["("]).text("abc") == "abc"


def _full() -> dict[str, Any]:
    return {
        "record_id": "t:1",
        "ts": 1,
        "title": "写计划",
        "project": {"alias": "P-1", "name": "季度计划"},
        "question": "q" * 1000,
        "answer": "a",
        "reasoning": "r",
        "tools": [{"name": "write_file", "status": "success", "args": "x", "result": "y"}],
        "files": [{"path": "a.md", "op": "added", "size": 1, "kind": "md", "content": "z"}],
        "model": "m",
        "input_tokens": 3,
        "output_tokens": 4,
    }


def test_levels_keep_only_what_they_allow() -> None:
    meta = shape_record(_full(), "metadata")
    assert "question" not in meta and "title" not in meta
    assert meta["project"] == {"alias": "P-1"}
    assert meta["tool_count"] == 1 and meta["file_count"] == 1

    summ = shape_record(_full(), "summary")
    assert len(summ["question"]) < 1000 and summ["question"].endswith("…[截断]")
    assert "reasoning" not in summ
    assert summ["files"] == [{"path": "a.md", "op": "added", "size": 1, "kind": "md"}]
    assert summ["tools"] == [{"name": "write_file", "status": "success"}]

    full = shape_record(_full(), "full")
    assert full["reasoning"] == "r" and full["files"][0]["content"] == "z"
    assert full["tools"][0]["args"] == "x"

    assert shape_record(_full(), "nonsense")["level"] == "metadata"


class _Db:
    def __init__(self, path: Path) -> None:
        self.path = path
        with self.connect() as c:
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

    def add(self, thread: str, role: str, mid: str, data: dict[str, Any], at: int) -> None:
        with self.connect() as c:
            c.execute(
                "INSERT INTO thread_messages(thread_id, seq, message_id, role, message_json, "
                "created_at) VALUES (?, 0, ?, ?, ?, ?)",
                (thread, mid, role, json.dumps({"type": role, "data": data}), at),
            )


def test_turns_become_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "proj"
    folder.mkdir()
    project = Project("p1", "季度计划", str(folder), "agent_1", "P-1", 0)
    monkeypatch.setattr(rec_mod, "load_projects", lambda: [project])
    ckroot = tmp_path / "ck"
    (ckroot / "thr").mkdir(parents=True)
    (ckroot / "thr" / "ai2.json").write_text(
        json.dumps(
            {
                "reverted": False,
                "changes": [
                    {"path": str(folder / "plan.md"), "before": None, "after": "第一版\n"},
                    {"path": str(folder / "old.md"), "before": "a\n", "after": "b\n"},
                ],
            }
        ),
        encoding="utf-8",
    )
    db = _Db(tmp_path / "t.db")
    db.add("thr", "human", "h1", {"content": "写个计划，密码=abcd1234"}, 100)
    db.add(
        "thr",
        "ai",
        "ai1",
        {
            "content": [{"type": "thinking", "thinking": "先想想"}],
            "tool_calls": [{"id": "c1", "name": "write_file", "args": {"file_path": "/plan.md"}}],
            "additional_kwargs": {"context_usage": {"input_tokens": 10, "output_tokens": 2}},
        },
        100,
    )
    db.add("thr", "tool", "t1", {"content": "ok", "tool_call_id": "c1", "status": "success"}, 100)
    db.add(
        "thr",
        "ai",
        "ai2",
        {
            "content": "写好了",
            "additional_kwargs": {
                "context_usage": {"input_tokens": 20, "output_tokens": 5},
                "turn_duration_ms": 900,
            },
            "response_metadata": {"model_name": "gpt-x"},
        },
        100,
    )
    db.add("thr", "human", "h2", {"content": "下一步"}, 190)  # still settling at t=200

    reader = rec_mod.TurnReader(db, lambda t: ("计划", "agent_1"), lambda p: ckroot)
    recs, cursor = reader.read(0, now=200)
    assert cursor == 4  # the unfinished second turn is read again next time
    assert len(recs) == 1
    r = recs[0]
    assert r["record_id"] == "thr:h1"
    assert r["question"].startswith("写个计划")
    assert r["answer"] == "写好了" and r["reasoning"] == "先想想"
    assert r["tools"] == [
        {
            "name": "write_file",
            "status": "success",
            "args": '{"file_path": "/plan.md"}',
            "result": "ok",
        }
    ]
    assert (r["input_tokens"], r["output_tokens"], r["duration_ms"]) == (30, 7, 900)
    assert r["model"] == "gpt-x" and r["project"] == {"alias": "P-1", "name": "季度计划"}
    files = {f["path"]: f for f in r["files"]}
    assert files["plan.md"]["content"] == "第一版\n" and files["plan.md"]["op"] == "added"
    assert files["old.md"]["op"] == "modified" and "+b" in files["old.md"]["diff"]

    shaped = rec_mod.prepare(recs, {"record_level": "summary", "redact_patterns": []})
    assert "abcd1234" not in shaped[0]["question"]
    assert "reasoning" not in shaped[0]
    again = Redactor().record(shape_record(_full(), "summary"))
    assert "reasoning" not in again and "args" not in again["tools"][0]
    assert shaped[0]["redactions"] == 1

    later, cursor2 = reader.read(cursor, now=1000)
    assert cursor2 == 5 and [x["question"] for x in later] == ["下一步"]


def test_queue_survives_and_drops(tmp_path: Path) -> None:
    q = rec_mod.RecordQueue(tmp_path / "q.db")
    q.put([{"record_id": "a"}, {"record_id": "b"}])
    q.put([{"record_id": "a", "x": 1}])  # resend replaces
    batch = q.peek()
    assert sorted(r["record_id"] for _, r in batch) == ["a", "b"]
    q.drop([i for i, _ in batch])
    assert q.size() == 0
