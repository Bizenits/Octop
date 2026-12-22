"""Content check, audit search, spot checks, duties, two-step sign-in and memory rules."""

from __future__ import annotations

import json
import random
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mindpool_ext.client.dlp_notices import DlpNotices
from mindpool_ext.client.memory_rules import install_memory_confirmation, with_save_approval
from mindpool_ext.client.records import prepare
from mindpool_ext.server import (
    collab_routes,
    compliance_routes,
    department_routes,
    mcp_routes,
    ops_routes,
    org_routes,
    privacy_routes,
    releases,
    reliability_routes,
    routes,
    twin_routes,
)
from mindpool_ext.server.access import ROUTES, AccessError, DutySettings, MfaSettings
from mindpool_ext.server.admin_log import ADMIN_PREFIX
from mindpool_ext.server.dlp import (
    EXAMPLE_RULES,
    Checker,
    DlpRule,
    DlpSettings,
    Unavailable,
    notice_header,
)
from mindpool_ext.server.policy import DEFAULT_NOTICE, OLD_DEFAULT_NOTICES, with_check_notice
from mindpool_ext.server.spotcheck import SpotCheckError, draw
from pydantic import ValidationError
from test_departments import rt  # noqa: F401

EXAMPLE = Checker(list(EXAMPLE_RULES))
MODULES = (
    routes,
    department_routes,
    privacy_routes,
    mcp_routes,
    twin_routes,
    releases,
    compliance_routes,
    org_routes,
    reliability_routes,
    collab_routes,
    ops_routes,
)


def ask(text: str, **more):
    return {"model": "m", "messages": [{"role": "user", "content": text}], **more}


def sent(checked) -> str:
    return checked.body["messages"][0]["content"]


# ── Checking ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("电话13800138000，请回电", "电话[已脱敏:手机号]，请回电"),
        ("手机 +86 138-0013-8000", "手机 [已脱敏:手机号]"),
        ("身份证11010519491231002X。", "身份证[已脱敏:身份证号]。"),
        ("卡号 6222 0212 3456 7890 127", None),
        ("key=sk-abcdefghijklmnopqrstuv", "key=[已脱敏:密钥和令牌]"),
        ('password: "Abc12345!"', 'password: "[已脱敏:密码]"'),
        ("密码是Abc12345，别外传", "密码是[已脱敏:密码]，别外传"),
    ],
)
def test_personal_data_and_secrets_are_replaced(text, out):
    checked = EXAMPLE.check(ask(text))
    if out is None:  # not a valid card number: left alone
        assert not checked.hits and sent(checked) == text
    else:
        assert sent(checked) == out and [h.count for h in checked.at("mask")] == [1]


@pytest.mark.parametrize(
    "text",
    [
        "password = get_password()",
        "token = self._token2",
        "const secret = config.secretKey;",
        "password: str | None = None",
        "订单号 202612221234567890",
        "时间戳 1766400000000，雪花 1734567890123456789",
        "0.13800138000",
        "11010519491231002１",
        "second internal 普通的一句话",
    ],
)
def test_ordinary_text_and_code_pass_unchanged(text):
    checked = EXAMPLE.check(ask(text))
    assert not checked.hits and sent(checked) == text


def test_valid_card_number_is_replaced():
    assert "已脱敏:银行卡号" in sent(EXAMPLE.check(ask("卡号 4111 1111 1111 1111")))


def test_levels_and_the_whole_call_is_covered():
    call = ask("你好")
    call["messages"] += [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"content": "电话13800138000 内部资料"}),
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": json.dumps({"text": "机密★ 五年"})},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "看图，13900139000"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,13800138000"}},
            ],
        },
    ]
    before = json.dumps(call)
    checked = EXAMPLE.check(call)
    assert json.dumps(call) == before  # the caller's body is not touched
    assert [(h.rule.name, h.source) for h in checked.at("block")] == [("密级标注", "tool")]
    assert [(h.rule.name, h.source) for h in checked.at("remind")] == [
        ("内部资料标注", "assistant")
    ]
    assert [(h.rule.name, h.count) for h in checked.at("mask")] == [("手机号", 2)]
    args = checked.body["messages"][1]["tool_calls"][0]["function"]["arguments"]
    assert json.loads(args)["content"] == "电话[已脱敏:手机号] 内部资料"  # still valid JSON
    assert "13800138000" in checked.body["messages"][3]["content"][1]["image_url"]["url"]
    assert json.loads(notice_header(checked.at("remind")))[0]["rule"] == "内部资料标注"
    assert notice_header(checked.at("remind")).isascii()


def test_a_text_that_starts_like_a_picture_is_still_checked():
    assert EXAMPLE.check(ask("data:image/png;base64,机密★")).at("block")


def test_context_never_shows_what_a_pattern_found():
    text = "内部资料：张三 13800138000 密码：Abc12345 卡 4111111111111111"
    hits = EXAMPLE.check(ask(text)).hits
    for hit in hits.values():
        assert "13800138000" not in hit.context and "Abc12345" not in hit.context
    assert "内部资料" in hits["ex-internal"].context


def test_text_hidden_in_json_or_in_a_file_field_is_found():
    nested = json.dumps(json.dumps({"a": "密级：机密 13800138000"}))
    checked = EXAMPLE.check(ask(nested))
    assert checked.at("block") and checked.at("mask")
    assert json.loads(json.loads(sent(checked)))["a"] == "密级：机密 [已脱敏:手机号]"
    call = ask("看文件")
    call["messages"][0]["content"] = [{"type": "file", "file": {"file_data": "机密★" * 100}}]
    assert EXAMPLE.check(call).at("block")


def test_a_repeated_placeholder_is_not_a_hit_and_keeps_json_valid():
    checker = Checker([DlpRule(name='名"单', level="mask", words=["单号A1"])])
    out = sent(checker.check(ask(json.dumps({"a": "单号A1"}))))
    assert json.loads(out) == {"a": "[已脱敏:名单]"}
    same = Checker([DlpRule(name="猎户座", level="mask", words=["猎户座"])])
    assert not same.check(ask("[已脱敏:猎户座]")).hits


def test_latin_words_match_whole_words_only():
    checker = Checker([DlpRule(name="w", level="block", words=["Orion"])])
    assert checker.check(ask("the orion plan")).hits and checker.check(ask("项目Orion计划")).hits
    assert not checker.check(ask("orionis")).hits


def test_bad_rules_are_refused():
    for bad in (
        {"name": "a", "level": "block", "kind": "regex", "pattern": "("},
        {"name": "a", "level": "block", "kind": "regex", "pattern": "x*"},
        {"name": "a", "level": "block", "kind": "words", "words": []},
        {"name": "a", "level": "block", "kind": "words", "words": ["的"]},
        {"name": "a", "level": "block", "kind": "builtin"},
    ):
        with pytest.raises(ValidationError):
            DlpRule(**bad)
    with pytest.raises(ValidationError):
        DlpSettings(enabled=True, rules=[])


# ── Failing closed, and events ───────────────────────────────────────────────

DEVICE = SimpleNamespace(device_id="d1", user_id=2, mode="work")
SESSION = {"session_id": "s1", "project_alias": "p"}


def test_no_or_broken_rules_stop_the_call(rt):  # noqa: F811
    rt.store.put_policy({}, 0, name="dlp")
    for body in ({}, {"enabled": True, "rules": []}, {"rules": [{"name": "x"}]}):
        rt.store.put_policy(body, 0, name="dlp")
        with pytest.raises(Unavailable):
            rt.dlp.check_call(ask("你好"))
        assert rt.dlp.public_settings()["ready"] is False
    rt.store.put_policy({"enabled": False, "rules": []}, 0, name="dlp")
    assert rt.dlp.check_call(ask("机密★")) is None


def test_a_pattern_that_blows_up_stops_the_call(rt, monkeypatch):  # noqa: F811
    monkeypatch.setattr("mindpool_ext.server.dlp.PATTERN_SECONDS", 0.1)
    slow = DlpRule(name="slow", level="mask", kind="regex", pattern=r"(a|aa)+$")
    rt.store.put_policy(DlpSettings(rules=[slow]).model_dump(), 1, name="dlp")
    with pytest.raises(Unavailable):
        rt.dlp.check_call(ask("a" * 60 + "b"))


def test_one_event_per_conversation_and_an_approved_appeal_opens_it(rt):  # noqa: F811
    def call(text="机密★ 13800138000", sid="s1"):
        checked = rt.dlp.check_call(ask(text), session_id=sid, device_id="d1")
        return checked, rt.dlp.record(checked, DEVICE, {**SESSION, "session_id": sid})

    _, fresh = call()
    assert {h.rule.name for h in fresh} == {"密级标注", "手机号"}
    assert call()[1] == []  # the same conversation again is not news
    found = rt.dlp.events()
    assert found["total"] == 2
    event = next(e for e in found["rows"] if e["level"] == "block")
    assert "13800138000" not in event["context"] and "机密★" in event["context"]

    assert not rt.dlp.appeal(event["id"], 3, "不是我的")
    assert rt.dlp.appeal(event["id"], 2, "这是公开样例")
    assert not rt.dlp.appeal(event["id"], 2, "再来一次")
    assert rt.dlp.events()["waiting"] == 1
    assert rt.dlp.decide(event["id"], 1, True, "可以")
    checked, _ = call()
    assert not checked.at("block") and checked.at("mask")  # only that rule
    assert call(sid="s2")[0].at("block")  # and only that conversation

    counts = rt.dlp.counts(0, int(time.time()) + 10)
    assert counts == {"block": 2, "mask": 2, "remind": 0, "appeals": 1}


def test_background_calls_are_kept_but_not_announced_or_opened(rt):  # noqa: F811
    sid = "background-abc"
    checked = rt.dlp.check_call(ask("机密★ 名单"), session_id=sid, device_id="d1")
    assert rt.dlp.record(checked, DEVICE, {**SESSION, "session_id": sid}) == []
    event = rt.dlp.events()["rows"][0]
    assert event["background"]
    assert not rt.dlp.appeal(event["id"], 2, "这是公开样例")
    rt.dlp.decide(event["id"], 1, True, "")
    assert rt.dlp.check_call(ask("机密★"), session_id=sid, device_id="d1").at("block")


def test_personal_mode_keeps_no_content(rt):  # noqa: F811
    device = SimpleNamespace(device_id="d2", user_id=2, mode="personal")
    rt.dlp.record(rt.dlp.check_call(ask("内部资料")), device, SESSION)
    assert [e["context"] for e in rt.dlp.events()["rows"]] == [""]


def test_the_servers_own_analysis_is_checked_too(rt):  # noqa: F811
    assert "机密" not in rt.dlp.clean_text("机密★ 项目")
    assert rt.dlp.clean_text("电话13800138000") == "电话[已脱敏:手机号]"


def test_employees_confirm_again_when_the_check_arrives(rt):  # noqa: F811
    rt._announce_check()
    assert rt.policy()[1] == 0  # a new server: nobody confirmed anything yet
    rt.store.add_consent(user_id=2, device_id="d1", version=1)
    policy, _ = rt.policy()
    policy.notice_text = "公司自己写的说明"
    rt.store.put_policy(policy.model_dump(), 1)
    rt._announce_check()
    work, _ = rt.policy()
    assert work.notice_version == 2 and work.notice_text.startswith("公司自己写的说明\n")
    assert "敏感内容检查" in work.notice_text
    assert rt.policy("personal")[0].notice_version == 2
    assert with_check_notice(OLD_DEFAULT_NOTICES[-1], "work") == DEFAULT_NOTICE
    assert with_check_notice(DEFAULT_NOTICE, "work") == DEFAULT_NOTICE


# ── Audit search ─────────────────────────────────────────────────────────────


def _octop_log(rt):  # noqa: F811
    with rt.server.services.db.transaction() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY, ts INTEGER, "
            "actor TEXT, action TEXT, target TEXT, payload TEXT)"
        )
        conn.execute("INSERT INTO users(id, username) VALUES (1, 'boss')")
        conn.execute(
            "INSERT INTO audit_log(ts, actor, action, target) VALUES (?, 'boss', 'auth.login', '1')",
            (int(time.time()) - 100,),
        )


def test_audit_search_filters_by_person_time_and_action(rt):  # noqa: F811
    _octop_log(rt)
    rt.admin_log.add(
        1, "PUT /policy", {}, [{"field": "daily_token_quota", "before": 0, "after": 9}]
    )
    rt.store.log_record_view(viewer_id=3, owner_id=2, record_id="r1", action="open")
    rt.store.add_consent(user_id=2, device_id="d1", version=4)
    everything = rt.audit.search()
    assert everything["total"] == 4
    assert {(a["kind"], a["action"]) for a in everything["actions"]} == {
        ("change", "PUT /policy"),
        ("view", "open"),
        ("consent", "confirm"),
        ("system", "auth.login"),
    }
    assert [r["action"] for r in rt.audit.search(actor=1)["rows"]] == ["PUT /policy", "auth.login"]
    (view,) = rt.audit.search(kind="view", subject=2)["rows"]
    assert (view["actor"], view["subject"], view["target"]) == ("u3", "u2", "r1")
    now = int(time.time())
    assert rt.audit.search(until=now - 50)["total"] == 1
    assert rt.audit.search(since=now - 50)["total"] == 3
    assert rt.audit.search(action="PUT /policy")["total"] == 1
    assert len(rt.audit.search(limit=1, offset=3)["rows"]) == 1


# ── Spot checks ──────────────────────────────────────────────────────────────


def _records(rt, n=12, user=2, ts=None):  # noqa: F811
    with rt.server.services.db.transaction() as conn:
        for i in range(n):
            conn.execute(
                "INSERT INTO mindpool_records(id, ts, received_at, user_id, device_id, level, body, "
                "project_name) VALUES (?, ?, 0, ?, 'd1', 'full', '{}', '周报|项目')",
                (f"r{user}-{i}", ts or int(time.time()), user),
            )


def test_sample_is_capped_per_person():
    records = [(f"a{i}", 1, i) for i in range(50)] + [("b", 2, 60)]
    picked = draw(records, 20, 3, random.Random(1))
    assert len(picked) == 4 and ("b", 2, 60) in picked


def test_a_month_is_drawn_marked_and_reported(rt):  # noqa: F811
    start, _ = rt.spot_checks._month(rt.spot_checks._last_month())
    _records(rt, ts=start + 5)
    _records(rt, user=3, ts=start + 6)
    check_id = rt.spot_checks.draw_last_month()
    assert rt.spot_checks.draw_last_month() is None  # once a month
    check = rt.spot_checks.get(check_id)
    assert check["automatic"] and check["totals"]["records"] == 24 and len(check["items"]) == 6
    item = check["items"][0]
    assert rt.spot_checks.mark(check_id, item["id"], "issue", "客户名单\n写进了提问", 1)
    with pytest.raises(SpotCheckError):
        rt.spot_checks.create(check["month"], 1)
    with rt.server.services.db.transaction() as conn:
        conn.execute("DELETE FROM mindpool_records WHERE id = ?", (check["items"][1]["record_id"],))
    month, text = rt.spot_checks.report(check_id)
    assert month == check["month"] and "发现问题 1 条" in text and "还有 5 条没看完" in text
    assert "客户名单 写进了提问" in text and "周报\\|项目" in text and "记录已删除" in text


def test_a_sample_drawn_mid_month_is_replaced_when_the_month_is_over(rt):  # noqa: F811
    month = rt.spot_checks._last_month()
    start, _ = rt.spot_checks._month(month)
    early = rt.spot_checks.create(month, 1)
    with rt.server.services.db.transaction() as conn:
        conn.execute("UPDATE mindpool_spot_checks SET created_at = ?", (start + 9,))
    assert rt.spot_checks.draw_last_month() not in (None, early)


@pytest.mark.parametrize(
    ("today", "last"), [((2026, 1), "2025-12"), ((2026, 2), "2026-01"), ((2026, 12), "2026-11")]
)
def test_last_month(rt, monkeypatch, today, last):  # noqa: F811
    from datetime import UTC, datetime

    monkeypatch.setattr(rt, "local_midnight", lambda: datetime(*today, 9, tzinfo=UTC))
    assert rt.spot_checks._last_month() == last
    start, end = rt.spot_checks._month(last)
    assert end == int(datetime(*today, 1, tzinfo=UTC).timestamp()) and start < end


# ── Duties and two-step sign-in ──────────────────────────────────────────────

ROLES = {1: "admin", 2: "user", 3: "user", 4: "user", 5: "admin"}


@pytest.fixture
def people(rt):  # noqa: F811
    rows = {
        i: SimpleNamespace(
            id=i, username=f"u{i}", display_name=None, role=r, disabled=0, password_hash="x"
        )
        for i, r in ROLES.items()
    }
    rt.server.services.user_repo = SimpleNamespace(
        get=rows.get, list=lambda include_disabled=False: list(rows.values())
    )
    return rows


def who(uid: int):
    from octop.infra.users.identity import User

    return User(id=uid, username=f"u{uid}", role=ROLES[uid], display_name=None)


@pytest.fixture
def app(rt, people):  # noqa: F811
    app = FastAPI()
    app.state.mindpool_server = rt
    app.state.octop_server = SimpleNamespace(_started=True, **vars(rt.server))
    for module in MODULES:
        app.include_router(module.admin)

    @app.middleware("http")
    async def sign_in(request, call_next):
        request.state.octop_user = who(int(request.headers["x-user"]))
        return await call_next(request)

    return app


def _admin_routes():
    for r in (r for m in MODULES for r in m.admin.routes):
        path = getattr(r, "path", "")
        if path.startswith(ADMIN_PREFIX + "/"):
            for method in r.methods:
                yield f"{method} {path.removeprefix(ADMIN_PREFIX)}"


SPLIT = DutySettings(enabled=True, system=[1], audit=[2], business=[3])


def test_every_admin_route_has_a_duty():
    assert set(_admin_routes()) == set(ROUTES)


def test_nobody_reaches_another_dutys_pages(app, rt):  # noqa: F811
    http = TestClient(app, raise_server_exceptions=False)

    def status(route, uid):
        method, path = route.split(" ", 1)
        path = path.replace("{user_id}", "4")
        return http.request(method, ADMIN_PREFIX + path, headers={"x-user": str(uid)}, json=None)

    for route in ROUTES:  # not separated: admins everything, others nothing
        assert status(route, 4).status_code == 403
    assert status("GET /dlp", 5).status_code == 200
    rt.access.save_duties(SPLIT, who(1))
    for uid, duty in ((1, "system"), (2, "audit"), (3, "business"), (4, ""), (5, "")):
        for route, allowed in ROUTES.items():
            refused = status(route, uid).status_code == 403
            assert refused == (duty not in allowed), (uid, route)


def test_duties_are_apart_and_changing_them_takes_two(rt, people):  # noqa: F811
    with pytest.raises(ValidationError):
        DutySettings(enabled=True, system=[1], audit=[1], business=[3])
    with pytest.raises(ValidationError):
        DutySettings(enabled=True, system=[1], audit=[2])
    access = rt.access
    for bad in (
        {"system": [1], "audit": [5], "business": [3]},  # an Octop admin as auditor
        {"system": [1, 4], "audit": [2], "business": [3]},  # an ordinary user as system admin
        {"system": [5], "audit": [2], "business": [3]},  # locks out the person turning it on
    ):
        with pytest.raises(AccessError):
            access.save_duties(DutySettings(enabled=True, **bad), who(1))
    assert access.save_duties(SPLIT, who(1)) is True
    assert access.protected_accounts() == {2, 3}

    wanted = DutySettings(enabled=True, system=[1], audit=[4], business=[3])
    assert access.save_duties(wanted, who(1)) is False
    assert access.duties().audit == [2]
    ts = access.proposal().ts
    with pytest.raises(AccessError):
        access.confirm(who(1), ts)
    with pytest.raises(AccessError):
        access.confirm(who(2), ts + 1)  # not the proposal that was read
    access.confirm(who(2), ts)
    assert access.duties().audit == [4] and access.proposal() is None

    people[4].role = "admin"  # an auditor who became an Octop admin loses the duty
    ROLES_4 = who(4)
    ROLES_4.role = "admin"
    assert access.of(ROLES_4) == set()


def test_recovery_switch(rt, people, monkeypatch):  # noqa: F811
    rt.access.save_duties(SPLIT, who(1))
    monkeypatch.setenv("MINDPOOL_DUTIES_OFF", "1")
    assert rt.access.of(who(5)) == {"system", "audit", "business"}


def test_two_step_sign_in_is_required_of_local_admins_only(rt, people, monkeypatch):  # noqa: F811
    protected = {1}
    monkeypatch.setattr(rt.access, "has_mfa", lambda uid: uid in protected)
    with pytest.raises(AccessError):
        rt.access.save_mfa(MfaSettings(require=True), who(5))
    rt.access.save_mfa(MfaSettings(require=True), who(1))
    assert rt.access.lacks_mfa(who(5)) and not rt.access.lacks_mfa(who(1))
    assert not rt.access.lacks_mfa(who(4))  # not an admin
    people[5].password_hash = None  # signs in through the company
    assert not rt.access.lacks_mfa(who(5))
    rt.access.save_duties(SPLIT, who(1))
    assert rt.access.lacks_mfa(who(2))


def test_admins_cannot_touch_the_other_duties_accounts(rt, people):  # noqa: F811
    from mindpool_ext.server.access import install_access

    app = FastAPI()

    @app.api_route("/api/users/{rest:path}", methods=["GET", "POST", "PATCH", "DELETE"])
    async def anything() -> str:
        return "ok"

    install_access(app, rt)
    http = TestClient(app)
    rt.access.save_duties(SPLIT, who(1))
    assert http.post("/api/users/2/reset-password").status_code == 403
    assert http.delete("/api/users/3/mfa").status_code == 403
    assert http.patch("/api/users/2").status_code == 403
    assert http.post("/api/users/batch", json={"user_ids": [4, 2]}).status_code == 403
    assert http.post("/api/users/batch", json={"user_ids": [4]}).status_code == 200
    assert http.patch("/api/users/4").status_code == 200
    assert http.get("/api/users/2").status_code == 200


# ── On the employee's computer ───────────────────────────────────────────────


def test_notices_are_shown_once():
    notices = DlpNotices()
    notices.add(json.dumps([{"level": "remind", "rule": "内部资料", "hits": 1}]))
    notices.add(json.dumps([{"level": "block", "rule": "x", "hits": 1}]))
    for broken in ("", "nonsense", "[1]", '[{"level":"mask"}]'):
        notices.add(broken)
    first = notices.after(0)
    assert first["last"] == 1 and [i["rule"] for i in first["items"]] == ["内部资料"]
    assert notices.after(1)["items"] == [] and len(notices.after(99)["items"]) == 1


def test_saving_a_memory_always_asks():
    assert with_save_approval({"enabled": False, "tools": ["execute"]})["tools"] == ["memory_save"]
    assert with_save_approval({"enabled": True, "tools": ["delete"]})["tools"] == [
        "delete",
        "memory_save",
    ]
    default = with_save_approval({"enabled": True, "tools": "default"})["tools"]
    assert len(default) > 1 and default[-1] == "memory_save"


def test_extracted_memories_wait_for_the_employee(tmp_path):
    from octop_memory import Memory
    from octop_memory.service import MemoryService

    class Model:
        def __getattr__(self, name):
            if name == "call_llm":
                return lambda *a, **k: json.dumps(
                    {
                        "candidates": [
                            {
                                "candidate_type": "Preference",
                                "title": "喜欢简短",
                                "assertion": "用户喜欢简短的回答",
                                "verbatim_quote": "请记得我喜欢简短的回答",
                                "subject": {"name": "User", "entity_type": "User"},
                                "confidence": "high",
                                "importance": "high",
                                "source_refs": [event_id],
                                "quote_event_id": event_id,
                                "recommended_action": "promote",
                            }
                        ]
                    },
                    ensure_ascii=False,
                )
            raise AttributeError(name)

    install_memory_confirmation()
    install_memory_confirmation()  # twice is the same as once
    memory = Memory(
        namespace="t", backend="sqlite", backend_config={"db_path": str(tmp_path / "m")}
    )
    service = MemoryService(memory, llm=Model())
    service.capture_turn(
        user="请记得我喜欢简短的回答，以后都这样", assistant="好的，以后尽量简短。", session_id="s"
    )
    event_id = memory.list_raw(limit=5)[-1].id
    result = service.extract("s")
    assert result.get("candidates") == 1, result
    assert result["promotion"] is None and memory.list_atoms(limit=5) == []
    assert [c.status for c in memory.list_candidates(status="pending")] == ["pending"]


def test_personal_records_leave_memory_out():
    rec = {
        "record_id": "r",
        "ts": 1,
        "tools": [
            {"name": "memory_search", "status": "ok", "args": "生日", "result": "五月"},
            {"name": "read_file", "status": "ok", "args": "a", "result": "b"},
        ],
    }
    for mode, result in (("personal", ""), ("work", "五月")):
        (out,) = prepare([json.loads(json.dumps(rec))], {"record_level": "full", "mode": mode})
        assert out["tools"][0]["result"] == result and out["tools"][1]["result"] == "b"
