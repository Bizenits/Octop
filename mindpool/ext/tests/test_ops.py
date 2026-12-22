"""Batch 14: feedback, overview, catalog stages, evaluations, citations, skill sharing."""

from __future__ import annotations

import asyncio
import base64
import json
from types import SimpleNamespace

import httpx
import pytest
from mindpool_ext import catalog as company_catalog
from mindpool_ext.server import ops as ops_mod
from mindpool_ext.server.ops import OpsError, OpsSettings, citations, grade, item_prompt
from mindpool_ext.server.runtime import ServerRuntime
from mindpool_ext.server.store import now

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.skill_packages import SkillPackageRepo
from octop.infra.db.repos.user_group_members import UserGroupMemberRepo
from octop.infra.db.repos.user_groups import UserGroupRepo
from octop.infra.db.repos.users import UserRepo


@pytest.fixture
def rt(tmp_path):
    db = SqlitePool(tmp_path / "o.db")
    run_migrations(db)
    users = UserRepo(db)
    ids = {n: users.create(username=n, role="user", display_name=n) for n in ("amin", "bai")}
    services = SimpleNamespace(
        db=db,
        user_repo=users,
        user_group_repo=UserGroupRepo(db),
        user_group_member_repo=UserGroupMemberRepo(db),
        provider_repo=SimpleNamespace(list_all=lambda: []),
        skill_package_repo=SkillPackageRepo(db),
        config=SimpleNamespace(database=None),
    )
    services.repos = services
    server = SimpleNamespace(
        services=services,
        config=SimpleNamespace(default_timezone="UTC"),
        paths=SimpleNamespace(skill_packages_dir=tmp_path / "packages"),
    )
    rt = ServerRuntime(server)
    for part in (
        rt.store,
        rt.departments.store,
        rt.alerts,
        rt.admin_log,
        rt.knowledge_log,
        rt.dlp,
        rt.ops,
        rt.analyzer.store,
        rt.cluster,
    ):
        part.ensure_schema()
    rt.dlp.seed()
    rt.ids = ids
    return rt


def _bundle(name="周报助手", files=None):
    files = files or [("weekly/SKILL.md", "# 周报\n先列本周完成，再列下周计划。".encode())]
    return {
        "kind": "skill_package",
        "meta": {"name": name, "description": "写周报"},
        "files": [{"path": p, "data": base64.b64encode(d).decode()} for p, d in files],
    }


def test_citations_and_grade():
    text = "按【公司知识：报销流程】处理，另见【知识:差旅标准】和【公司知识：报销流程】。"
    assert citations(text) == ["报销流程", "差旅标准"]
    assert citations("") == []
    g = grade("请先提交发票，再找主管审批", ["发票", "审批"], ["现金"])
    assert g == {"passed": True, "missing": [], "forbidden": []}
    g = grade("直接给现金", ["发票"], ["现金"])
    assert not g["passed"] and g["missing"] == ["发票"] and g["forbidden"] == ["现金"]


def test_item_prompt_uses_persona_and_skills():
    files = [
        ("SOUL.md", "你擅长财务。".encode()),
        ("skills/claim/SKILL.md", "报销技能".encode()),
        ("skills/claim/scripts/a.py", b"print(1)"),
        ("notes/deep.md", "不读".encode()),
    ]
    text = item_prompt("expert", {"name": "财务专家", "description": "管报销"}, files)
    assert "财务专家" in text and "你擅长财务" in text and "报销技能" in text
    assert "print(1)" not in text and "不读" not in text


def test_feedback_rate_change_and_handle(rt):
    me = rt.ids["amin"]
    r = rt.ops.add_feedback(
        user_id=me,
        device_id="d1",
        thread_id="t1",
        turn_at=100,
        rating="down",
        comment="数字不对",
        question="Q",
        answer="A",
        project_name="报表",
    )
    assert r["rating"] == "down"
    rows = rt.ops.feedback()
    assert len(rows) == 1 and rows[0]["comment"] == "数字不对" and rows[0]["user_label"]
    rt.ops.handle_feedback(rows[0]["id"], "handled", "已更正模板", 9)
    assert rt.ops.feedback(status="handled")[0]["note"] == "已更正模板"
    # Rating the same turn again updates it and opens it again.
    rt.ops.add_feedback(user_id=me, device_id="d1", thread_id="t1", turn_at=100, rating="up")
    rows = rt.ops.feedback()
    assert len(rows) == 1 and rows[0]["rating"] == "up" and rows[0]["status"] == "open"
    mine = rt.ops.my_feedback("d1", ["t1", "t2"])
    assert mine == [
        {"thread_id": "t1", "turn_at": 100, "rating": "up", "comment": "", "status": "open"}
    ]
    assert rt.ops.my_feedback("other", ["t1"]) == []
    rt.ops.add_feedback(user_id=me, device_id="d1", thread_id="t1", turn_at=100, rating="none")
    assert rt.ops.feedback() == []
    rt.ops.save_settings(OpsSettings(feedback_enabled=False), 1)
    with pytest.raises(OpsError):
        rt.ops.add_feedback(user_id=me, device_id="d1", thread_id="t", turn_at=1, rating="up")


def test_feedback_text_passes_content_check(rt):
    rt.ops.add_feedback(
        user_id=rt.ids["amin"],
        device_id="d1",
        thread_id="t1",
        turn_at=1,
        rating="down",
        comment="我的手机 13812345678",
        question="身份证 110101199003074514",
    )
    row = rt.ops.feedback()[0]
    assert "13812345678" not in row["comment"] and "110101199003074514" not in row["question"]


def test_pilot_stage_and_promotion_needs_passing_eval(rt):
    rt.store.put_catalog("expert", "e1", False, "", 1, ["g-all"])
    entry = rt.store.catalog()[0]
    assert rt.ops.visible(entry, {"g-all"}) and not rt.ops.visible(entry, {"g-x"})
    with pytest.raises(OpsError):
        rt.ops.set_stage("expert", "e1", "pilot", [], 1)
    rt.ops.set_stage("expert", "e1", "pilot", ["g-pilot"], 1)
    assert rt.ops.visible(entry, {"g-pilot"}) and not rt.ops.visible(entry, {"g-all"})
    with pytest.raises(OpsError, match="评测"):
        rt.ops.set_stage("expert", "e1", "official", [], 1)
    _fake_run(rt, "expert", "e1", passed=3, total=5)
    with pytest.raises(OpsError, match="3/5"):
        rt.ops.set_stage("expert", "e1", "official", [], 1)
    _fake_run(rt, "expert", "e1", passed=4, total=5)
    assert rt.ops.set_stage("expert", "e1", "official", [], 1)["stage"] == "official"
    assert rt.ops.visible(entry, {"g-all"})
    # A company that does not require evaluations promotes directly.
    rt.ops.set_stage("expert", "e1", "pilot", ["g-pilot"], 1)
    rt.ops.save_settings(OpsSettings(require_eval=False), 1)
    _fake_run(rt, "expert", "e1", passed=0, total=5)
    assert rt.ops.set_stage("expert", "e1", "official", [], 1)["stage"] == "official"
    rt.ops.forget_item("expert", "e1")
    assert rt.ops.stages() == {}


def _fake_run(rt, kind, ref_id, passed, total):
    import time

    time.sleep(0.001)
    with rt.server.services.db.transaction() as conn:
        conn.execute(
            "INSERT INTO mindpool_eval_runs(id, kind, ref_id, started_at, finished_at, status, "
            "passed, total) VALUES (?, ?, ?, ?, ?, 'ok', ?, ?)",
            (f"r{now()}{passed}{total}{kind}", kind, ref_id, now() + passed, now(), passed, total),
        )


def test_cases_and_eval_run(rt, monkeypatch):
    rt.ops.put_cases(
        "skill_package",
        "p1",
        [
            {"question": "怎么写周报", "must_include": ["本周", " "], "must_not": ["下班"]},
            {"question": "  "},
            {"question": "周报发给谁", "must_include": ["主管"]},
        ],
        1,
    )
    cases = rt.ops.cases("skill_package", "p1")
    assert [c["question"] for c in cases] == ["怎么写周报", "周报发给谁"]
    assert cases[0]["must_include"] == ["本周"]
    with pytest.raises(OpsError):
        rt.ops.put_cases("skill_package", "p1", [{"question": "q"}] * 51, 1)

    provider = SimpleNamespace(name="corp", api_key="k", base_url="http://m/v1")
    monkeypatch.setattr(rt, "provider_rows", lambda: [provider])
    rt.analyzer.save_settings(
        rt.analyzer.settings().model_copy(update={"provider": "corp", "model": "m1"}), 1
    )
    monkeypatch.setattr(
        company_catalog,
        "read_item",
        lambda server, kind, ref_id: ({"name": "周报"}, [("weekly/SKILL.md", "写周报".encode())]),
    )
    seen = []

    async def fake_ask(http, prov, model, system, question):
        seen.append((model, system, question))
        return "本周完成了 3 件事" if "怎么" in question else "发给同事"

    monkeypatch.setattr(ops_mod, "ask_model", fake_ask)

    async def go():
        rid = rt.ops.start_eval("skill_package", "p1", 7)
        with pytest.raises(OpsError):
            rt.ops.start_eval("skill_package", "p1", 7)
        for _ in range(50):
            await asyncio.sleep(0.01)
            if not rt.ops.evaluating("skill_package", "p1"):
                break
        return rid

    rid = asyncio.run(go())
    run = rt.ops.eval_runs("skill_package", "p1")[0]
    assert run["id"] == rid and run["status"] == "ok" and run["model"] == "m1"
    assert (run["passed"], run["total"]) == (1, 2)
    assert run["results"][1]["missing"] == ["主管"]
    assert "写周报" in seen[0][1]
    assert rt.ops.last_evals()[("skill_package", "p1")]["passed"] == 1


def test_eval_needs_cases_and_model(rt):
    with pytest.raises(OpsError, match="评测题"):
        rt.ops.start_eval("expert", "nope", 1)
    rt.ops.put_cases("expert", "e1", [{"question": "q"}], 1)
    with pytest.raises(OpsError, match="模型"):
        rt.ops.start_eval("expert", "e1", 1)


def test_ask_model_plain_completion():
    async def go():
        seen = {}

        def handler(request):
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"choices": [{"message": {"content": "好的"}}]})

        provider = SimpleNamespace(
            name="corp", api_key="k", base_url="http://m/v1", kind="openai", extra=None
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            text = await ops_mod.ask_model(http, provider, "m1", "sys", "问")
        return text, seen["body"]

    text, body = asyncio.run(go())
    assert text == "好的" and "response_format" not in body
    assert body["messages"][0] == {"role": "system", "content": "sys"}


def test_skill_submission_review(rt):
    me = rt.ids["amin"]

    async def go():
        sub = rt.ops.submit_skill(me, "d1", _bundle(), "团队都在用")
        rt.ops.submit_skill(me, "d1", _bundle("第二个"), "")
        return sub

    sub = asyncio.run(go())
    assert sub["status"] == "pending"
    assert len(rt.ops.submissions("pending")) == 2
    assert len(rt.ops.submissions(user_id=rt.ids["bai"])) == 0
    detail = rt.ops.submission(sub["id"])
    assert detail["files"][0]["path"] == "weekly/SKILL.md"
    assert "先列本周完成" in detail["files"][0]["text"]
    got = rt.ops.approve(
        sub["id"], 5, group_ids=["g-sales"], required=False, note="好用", stage="pilot"
    )
    pid = got["package_id"]
    meta, files = company_catalog.read_item(rt.server, "skill_package", pid)
    assert meta["name"] == "周报助手" and files[0][0] == "weekly/SKILL.md"
    entry = next(e for e in rt.store.catalog() if e["ref_id"] == pid)
    assert entry["group_ids"] == ["g-sales"]
    assert rt.ops.stage_of("skill_package", pid)["stage"] == "pilot"
    with pytest.raises(OpsError, match="审过"):
        rt.ops.approve(sub["id"], 5, group_ids=[], required=False, note="", stage="official")
    other = rt.ops.submissions("pending")[0]
    assert rt.ops.reject(other["id"], 5, "和已有的重复")["status"] == "rejected"
    mine = rt.ops.submissions(user_id=me)
    assert {s["status"] for s in mine} == {"approved", "rejected"}


def test_skill_submission_limits(rt):
    with pytest.raises(OpsError, match="没有文件"):
        rt.ops.submit_skill(1, "d1", {"meta": {"name": "x"}, "files": []}, "")
    bad = {"meta": {"name": "x"}, "files": [{"path": "../evil", "data": "eA=="}]}
    with pytest.raises(OpsError, match="没有文件"):
        rt.ops.submit_skill(1, "d1", bad, "")
    rt.ops.save_settings(OpsSettings(submissions_enabled=False), 1)
    with pytest.raises(OpsError, match="没有开放"):
        rt.ops.submit_skill(1, "d1", _bundle(), "")


def test_overview_counts(rt):
    me, other = rt.ids["amin"], rt.ids["bai"]
    t = now()
    with rt.server.services.db.transaction() as conn:
        for i, (uid, tokens) in enumerate(((me, 100), (other, 50), (me, 10))):
            conn.execute(
                "INSERT INTO mindpool_gateway_usage(id, ts, user_id, device_id, model, provider, "
                "upstream_model, total_tokens, status, department_id) "
                "VALUES (?, ?, ?, 'd', 'm', 'p', 'm', ?, 'ok', 'g1')",
                (f"u{i}", t - 5, uid, tokens),
            )
        conn.execute(
            "INSERT INTO mindpool_records(id, ts, received_at, user_id, device_id, level, body) "
            "VALUES ('r1', ?, ?, ?, 'd', 'full', ?)",
            (t - 5, t, me, json.dumps({"answer": "见【公司知识：报销流程】"}, ensure_ascii=False)),
        )
    rt.ops.add_feedback(user_id=me, device_id="d", thread_id="t", turn_at=1, rating="down")
    o = rt.ops.overview(7)
    assert len(o["days"]) == 7
    assert o["active_today"] == 2 and o["active_week"] == 2
    assert o["tokens"] == 160 and o["turns"] == 1 and o["cited_turns"] == 1
    assert o["top_cited"] == [{"title": "报销流程", "count": 1}]
    assert o["feedback"] == {"up": 0, "down": 1, "open": 1}
    assert o["departments"][0]["group_id"] == "g1" and o["departments"][0]["people"] == 2
    assert o["days"][-1]["tokens"] == 160


def test_record_shows_citations(rt):
    with rt.server.services.db.transaction() as conn:
        conn.execute(
            "INSERT INTO mindpool_records(id, ts, received_at, user_id, device_id, level, body) "
            "VALUES ('r1', 1, 1, 1, 'd', 'full', ?)",
            (json.dumps({"answer": "按【公司知识：报销流程】"}, ensure_ascii=False),),
        )
    assert rt.store.get_record("r1")["citations"] == [{"title": "报销流程"}]
    assert rt.ops.cite_known(["报销流程"]) == [{"title": "报销流程", "id": ""}]
