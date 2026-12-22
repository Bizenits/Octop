"""Batch 13: project search, Office files and the project timeline."""

from __future__ import annotations

import json
import time

import pytest
from mindpool_ext.client import project_tools as pt
from mindpool_ext.client.projects import Project
from mindpool_ext.client.records import timeline_turns


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    root = tmp_path / "proj"
    (root / "docs").mkdir(parents=True)
    (root / ".octop").mkdir()
    (root / "docs" / "合同.md").write_text(
        "甲方应在三十日内付款。违约金为合同总额的百分之五。", encoding="utf-8"
    )
    (root / "notes.txt").write_text("quarterly revenue grew in Jakarta", encoding="utf-8")
    (root / ".octop" / "hidden.md").write_text("违约金 hidden", encoding="utf-8")
    (root / "gbk.txt").write_bytes("报销制度：每月五日前提交".encode("gb18030"))
    return Project("p1", "项目", str(root), "agent1", "P-1", 0)


def test_search_text_short_words_and_hidden_dirs(project):
    idx = pt.ProjectIndex(project)
    assert idx.refresh()["files"] == 3
    hits = idx.search("违约金")
    assert [h["path"] for h in hits] == ["docs/合同.md"] and "违约金" in hits[0]["snippet"]
    assert [h["path"] for h in idx.search("付款")] == ["docs/合同.md"]  # two characters
    assert [h["path"] for h in idx.search("revenue Jakarta")] == ["notes.txt"]
    assert [h["path"] for h in idx.search("报销")] == ["gbk.txt"]
    assert idx.search("合同")[0]["path"] == "docs/合同.md"  # by file name too
    assert idx.search("") == []


def test_index_follows_changes(project):
    idx = pt.ProjectIndex(project)
    idx.refresh()
    root = idx.root
    (root / "notes.txt").unlink()
    time.sleep(0.01)
    (root / "docs" / "合同.md").write_text("改过的条款：仲裁地点在上海", encoding="utf-8")
    changed = idx.refresh()
    assert changed["removed"] == 1 and changed["updated"] == 1
    assert idx.search("revenue") == [] and idx.search("仲裁")[0]["path"] == "docs/合同.md"


def test_office_files_are_written_read_and_searchable(project):
    c = pt.OfficeContent(
        title="周报",
        markdown="# 本周进展\n- 完成招标文件\n1. 下周评审\n\n| 项目 | 状态 |\n| --- | --- |\n| 甲 | 进行中 |\n",
    )
    doc = pt.create_office(project, "报告/周报.docx", c)
    xls = pt.create_office(
        project,
        "数据.xlsx",
        pt.OfficeContent(sheets=[pt.Sheet(name="销售", rows=[["城市", "金额"], ["雅加达", 120]])]),
    )
    ppt = pt.create_office(
        project,
        "汇报.pptx",
        pt.OfficeContent(
            title="季度汇报", slides=[pt.Slide(title="亮点", bullets=["收入增长", "新客户"])]
        ),
    )
    assert "招标文件" in pt.extract_text(doc) and "进行中" in pt.extract_text(doc)
    assert "雅加达" in pt.extract_text(xls)
    assert "收入增长" in pt.extract_text(ppt)
    idx = pt.ProjectIndex(project)
    assert {h["path"] for h in idx.search("招标")} == {"报告/周报.docx"}
    assert {h["path"] for h in idx.search("雅加达")} == {"数据.xlsx"}


@pytest.mark.parametrize(
    "path,why",
    [
        ("../外面.docx", "只能写在项目文件夹里"),
        ("/etc/x.docx", "已经存在"),  # absolute paths are taken as inside the project
        (".octop/x.docx", "隐藏目录"),
        ("a.exe", ".docx"),
        ("docs/合同.md", ".docx"),
    ],
)
def test_office_refuses(project, path, why):
    if path == "/etc/x.docx":
        pt.create_office(project, "etc/x.docx", pt.OfficeContent(markdown="x"))
    with pytest.raises(pt.OfficeError, match=why.replace(".", r"\.")):
        pt.create_office(project, path, pt.OfficeContent(markdown="x"))


def test_journal_lists_and_removes_only_its_own(project):
    pt.create_office(project, "a.docx", pt.OfficeContent(markdown="x"))
    pt.note_created(project, "a.docx", "t1")
    assert [f["path"] for f in pt.created_files(project)] == ["a.docx"]
    with pytest.raises(pt.OfficeError):
        pt.remove_created(project, "docs/合同.md")
    assert pt.remove_created(project, "a.docx") is True
    assert pt.created_files(project)[0]["exists"] is False


def _row(i, tid, role, body, at):
    return {
        "id": i,
        "thread_id": tid,
        "role": role,
        "message_id": f"m{i}",
        "created_at": at,
        "message_json": json.dumps(body),
    }


def test_timeline_steps_in_order_and_still_running():
    rows = [
        _row(1, "t", "human", {"content": "整理合同"}, 100),
        _row(
            2,
            "t",
            "ai",
            {
                "content": "",
                "tool_calls": [
                    {"id": "c1", "name": "search_project_files", "args": {"query": "合同"}}
                ],
            },
            101,
        ),
        _row(
            3,
            "t",
            "tool",
            {"tool_call_id": "c1", "content": "- docs/合同.md", "status": "success"},
            102,
        ),
        _row(
            4,
            "t",
            "ai",
            {
                "content": "",
                "tool_calls": [
                    {"id": "c2", "name": "create_office_file", "args": {"path": "a.docx"}}
                ],
            },
            103,
        ),
        _row(5, "u", "human", {"content": "另一个对话"}, 104),
    ]
    turns = timeline_turns(rows)
    assert [t["question"] for t in turns] == ["整理合同", "另一个对话"]
    steps = turns[0]["steps"]
    assert [(s["tool"], s["status"]) for s in steps] == [
        ("search_project_files", "done"),
        ("create_office_file", "running"),
    ]
    assert turns[0]["ended_at"] == 103
