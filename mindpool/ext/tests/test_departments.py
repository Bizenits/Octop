"""Department policies, quota alerts, the auto model and Azure addresses."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
from types import SimpleNamespace

import pytest
from mindpool_ext.server.alerts import AlertSettings, Robot, crossed, signed_request
from mindpool_ext.server.departments import DepartmentConfig, PolicyOverride, effective_policy
from mindpool_ext.server.policy import (
    AutoModel,
    CommandRule,
    ModelRoute,
    PersonalPolicy,
    WorkPolicy,
    build_bundle,
    pick_auto,
    resolve_routes,
)
from mindpool_ext.server.runtime import ServerRuntime
from mindpool_ext.server.upstream import chat_endpoint

from octop.infra.db.pool import SqlitePool


def _server(tmp_path, groups, members):
    """The few Octop services departments use, on a real SQLite file."""
    server = SimpleNamespace(
        services=SimpleNamespace(
            db=SqlitePool(tmp_path / "s.db"),
            config=SimpleNamespace(default_timezone="Asia/Shanghai"),
            user_group_repo=SimpleNamespace(
                list_all=lambda: [
                    SimpleNamespace(user_group_id=g, name=n, enabled=on) for g, n, on in groups
                ]
            ),
            user_group_member_repo=SimpleNamespace(
                group_ids_for_user=lambda uid: {g for g, us in members.items() if uid in us},
                user_ids_for_group=lambda g: members.get(g, []),
            ),
            user_repo=SimpleNamespace(
                get=lambda uid: SimpleNamespace(
                    username=f"u{uid}", display_name=None, label=f"u{uid}", disabled=False
                )
            ),
        )
    )
    server.services.repos = server.services
    return server


@pytest.fixture
def rt(tmp_path):
    groups = [("g1", "销售部", True), ("g2", "研发部", True), ("g3", "旧部门", False)]
    rt = ServerRuntime(_server(tmp_path, groups, {"g1": [1, 2], "g2": [2, 3], "g3": [1]}))
    rt.store.ensure_schema()
    rt.departments.store.ensure_schema()
    rt.alerts.ensure_schema()
    rt.admin_log.ensure_schema()
    rt.knowledge_log.ensure_schema()
    rt.privacy.ensure_schema()
    rt.dlp.ensure_schema()
    rt.dlp.seed()
    rt.spot_checks.ensure_schema()
    rt.ops.ensure_schema()
    rt.collab.ensure_schema()
    rt.minutes.ensure_schema()
    rt.live.ensure_schema()
    rt.twins.ensure_schema()
    return rt


def test_first_department_that_sets_a_field_wins():
    base = WorkPolicy(daily_token_quota=100, approval_tools=["delete"])
    eff = effective_policy(
        base,
        [
            PolicyOverride(daily_token_quota=0),
            PolicyOverride(daily_token_quota=50, approval_tools=[], connector_access="listed"),
        ],
    )
    assert eff.daily_token_quota == 0  # 0 (no limit) is a setting, not "unset"
    assert eff.approval_tools == []
    assert eff.connector_access == "listed" and eff.connectors == []
    assert effective_policy(base, [PolicyOverride()]) is base


def test_department_order_and_scope(rt):
    rt.departments.store.put(
        "g1", DepartmentConfig(managers=[9], work=PolicyOverride(daily_token_quota=10)), 1
    )
    rt.departments.store.put("g2", DepartmentConfig(work=PolicyOverride(daily_token_quota=20)), 1)
    rt.departments.store.set_order(["g2", "g1"], 1)
    policy, _, dept = rt.policy_for(2)
    assert (policy.daily_token_quota, dept.name) == (20, "研发部")
    assert rt.policy_for(1)[0].daily_token_quota == 10
    assert rt.policy_for(7)[2] is None
    # Personal mode has its own overrides; a disabled group is ignored.
    assert rt.policy_for(2, "personal")[0].daily_token_quota != 20
    assert [d.group_id for d in rt.departments.of_user(1)] == ["g1"]
    assert rt.departments.people_managed_by(9) == {1, 2}
    assert rt.departments.people_managed_by(1) == set()


def test_department_change_reaches_the_client_without_a_new_version():
    a = build_bundle(WorkPolicy(), 4, [], "/gw", user_id=1)
    b = build_bundle(WorkPolicy(daily_token_quota=5), 4, [], "/gw", user_id=1)
    assert a["version"] == b["version"] and a["revision"] != b["revision"]
    assert a["revision"] == build_bundle(WorkPolicy(), 4, [], "/gw", user_id=1)["revision"]
    assert a["connectors"] is None
    assert "command_rules" not in build_bundle(PersonalPolicy(), 1, [], "/gw", user_id=1)


def test_alerts_are_raised_once_per_threshold(rt):
    assert crossed(79, 100) == [] and crossed(80, 100) == [80] and crossed(500, 100) == [100]
    assert crossed(5, 0) == []

    def spend(tokens):
        rt.store.record_gateway_call(
            user_id=1,
            device_id="d",
            model="m",
            provider="p",
            upstream_model="m",
            input_tokens=tokens,
            output_tokens=0,
            latency_ms=1,
            status="ok",
            department_id="g1",
        )
        rt.check_quotas(1, "work")

    rt.departments.store.put("g1", DepartmentConfig(monthly_token_quota=100), 1)

    async def run():
        for n in (50, 35, 5, 20, 1):
            spend(n)

    asyncio.run(run())
    got = sorted(a["threshold"] for a in rt.alerts.list())
    assert got == [80, 100]
    assert {a["label"] for a in rt.alerts.list()} == {"销售部"}
    assert rt.store.department_tokens_since("g1", 0) == 111
    assert rt.store.department_tokens_since("g2", 0) == 0


def test_robot_addresses_are_checked_and_never_shown(rt, monkeypatch):
    good = Robot(
        kind="wecom", name="群", url="https://qyapi.weixin.qq.com/send?key=abcdefghijklmnop"
    )
    rt.alerts.save_settings(AlertSettings(robots=[good]), 1)
    shown = rt.alerts.public_settings()["robots"][0]
    assert "abcdefghijkl" not in str(shown)
    # Saving without an address keeps it.
    rt.alerts.save_settings(AlertSettings(robots=[Robot(id=shown["id"], kind="wecom")]), 1)
    assert rt.alerts.settings().robots[0].url == good.url
    for bad in ("http://qyapi.weixin.qq.com/x", "https://127.0.0.1/x", "https://open.feishu.cn/x"):
        with pytest.raises(ValueError):
            rt.alerts.save_settings(AlertSettings(robots=[Robot(kind="wecom", url=bad)]), 1)
    monkeypatch.setenv("MINDPOOL_ALERT_HOSTS", "im.corp.test")
    rt.alerts.save_settings(
        AlertSettings(robots=[Robot(kind="feishu", url="https://im.corp.test/hook")]), 1
    )


def test_robot_signatures():
    url, body = signed_request(Robot(kind="feishu", url="https://f/x", secret="s"), "hi", 1000.5)
    want = base64.b64encode(hmac.new(b"1000\ns", b"", hashlib.sha256).digest()).decode()
    assert (url, body["timestamp"], body["sign"]) == ("https://f/x", "1000", want)
    url, body = signed_request(Robot(kind="dingtalk", url="https://d/x?a=1", secret="s"), "hi", 1.0)
    assert url.startswith("https://d/x?a=1&timestamp=1000&sign=") and "sign" not in body
    assert signed_request(Robot(kind="wecom", url="https://w/x"), "hi", 1.0)[0] == "https://w/x"


def _auto_policy():
    return WorkPolicy(
        models=[ModelRoute(id=m, provider="p", model=m) for m in ("small", "eyes", "long")],
        auto_model=AutoModel(
            enabled=True,
            text_model="small",
            vision_model="eyes",
            long_model="long",
            long_chars=1000,
        ),
    )


def _provider(**kw):
    base = {
        "id": "p1",
        "name": "p",
        "kind": "openai",
        "base_url": "https://api.test/v1",
        "api_key": "k",
        "enabled": True,
        "extra_json": None,
        "get_models": lambda: [{"id": m} for m in ("small", "eyes", "long")],
    }
    return SimpleNamespace(**{**base, **kw})


def test_auto_model_picks_by_images_and_length():
    routes = resolve_routes(_auto_policy(), [_provider()])
    assert [r["id"] for r in routes] == ["auto", "small", "eyes", "long"]
    auto = routes[0]

    def call(content):
        return pick_auto(auto, {"messages": [{"role": "user", "content": content}]})

    image = [
        {"type": "text", "text": "看"},
        {"type": "image_url", "image_url": {"url": "x" * 5000}},
    ]
    assert call("短") == "small"
    assert call("长" * 1000) == "long"
    assert call(image) == "eyes"
    public = build_bundle(_auto_policy(), 1, [_provider()], "/gw")["gateway"]["models"][0]
    assert public["id"] == "auto" and "auto" not in public
    assert resolve_routes(_auto_policy(), []) == []


def test_bad_command_rule_is_refused():
    with pytest.raises(ValueError):
        CommandRule(pattern="(")


@pytest.mark.parametrize(
    ("base", "want"),
    [
        (
            "https://r.openai.azure.com",
            "https://r.openai.azure.com/openai/deployments/gpt/chat/completions?api-version=2024-10-21",
        ),
        (
            "https://r.openai.azure.com/openai?api-version=2025-01-01-preview",
            "https://r.openai.azure.com/openai/deployments/gpt/chat/completions?api-version=2025-01-01-preview",
        ),
        (
            "https://r.openai.azure.com/openai/v1/",
            "https://r.openai.azure.com/openai/v1/chat/completions",
        ),
    ],
)
def test_azure_addresses(base, want):
    url, headers = chat_endpoint(_provider(kind="azure", base_url=base), "gpt")
    assert url == want
    assert headers["api-key"] == "k" and "Authorization" not in headers


def test_plain_openai_address():
    url, headers = chat_endpoint(_provider(), "gpt")
    assert url == "https://api.test/v1/chat/completions"
    assert headers["Authorization"] == "Bearer k"


def test_erasing_one_person_keeps_totals_and_the_audit_trail(rt):
    rt.releases.ensure_schema()
    rt.analyzer.store.ensure_schema()
    rt.privacy.ensure_schema()
    rt.oauth.ensure_schema()
    rt.twins.ensure_schema()
    for uid in (1, 2):
        rt.store.record_gateway_call(
            user_id=uid,
            device_id="d",
            model="m",
            provider="p",
            upstream_model="m",
            input_tokens=10,
            output_tokens=0,
            latency_ms=1,
            status="ok",
            department_id="g1",
        )
        rt.store.add_records(
            user_id=uid,
            device_id="d",
            records=[{"record_id": f"r{uid}", "ts": 10, "level": "full", "project": {}}],
        )
    rt.store.log_record_view(viewer_id=9, owner_id=1, record_id="", action="list")
    counts = rt.privacy.erase(1, "u1", 9, drop_adopted=False)
    assert counts["records"] == 1 and counts["usage"] == 1
    assert set(rt.privacy.counts(1).values()) == {0}
    assert rt.privacy.counts(2)["records"] == 1
    assert rt.store.department_tokens_since("g1", 0) == 20
    assert len(rt.store.list_record_views()) == 1
    assert rt.privacy.erasures()[0]["user_label"] == "u1"


def test_person_exception_wins_and_says_where_each_setting_came_from(rt):
    from mindpool_ext.server.departments import PersonException

    rt.store.put_policy(WorkPolicy(daily_token_quota=100, calls_per_minute=10).model_dump(), 9)
    rt.departments.store.put(
        "g1", DepartmentConfig(work=PolicyOverride(daily_token_quota=500, approval_tools=[])), 9
    )
    rt.departments.store.set_order(["g1", "g2"], 9)
    policy, _, dept, sources = rt.explain_policy(1, "work")
    assert (policy.daily_token_quota, dept.name) == (500, "销售部")
    assert sources["daily_token_quota"] == {"kind": "department", "name": "销售部"}
    assert sources["calls_per_minute"] == {"kind": "company"}

    exc = PersonException(
        note="季度项目", until="2999-12-31", work=PolicyOverride(daily_token_quota=5000)
    )
    rt.departments.store.put_exception(1, exc, 9)
    policy, _, _, sources = rt.explain_policy(1, "work")
    assert policy.daily_token_quota == 5000
    assert sources["daily_token_quota"]["kind"] == "person"
    assert sources["approval_tools"] == {"kind": "department", "name": "销售部"}
    # Personal mode keeps its own settings: the exception sets nothing there.
    assert rt.explain_policy(1, "personal")[3]["daily_token_quota"]["kind"] != "person"
    # Someone else is not touched.
    assert rt.explain_policy(3, "work")[0].daily_token_quota == 100

    # Past its last day it no longer applies, but it is still listed.
    rt.departments.store.put_exception(1, exc.model_copy(update={"until": "2000-01-01"}), 9)
    assert rt.explain_policy(1, "work")[0].daily_token_quota == 500
    assert 1 in rt.departments.store.exceptions()
    assert rt.departments.store.drop_exception(1)
    assert rt.departments.store.exception(1) is None
    assert not rt.departments.store.drop_exception(1)


def test_person_exception_dates_are_checked():
    from mindpool_ext.server.departments import PersonException
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        PersonException(until="next week")
    assert PersonException(until="").active("2026-12-22")
    assert PersonException(until="2026-12-22").active("2026-12-22")
    assert not PersonException(until="2026-12-21").active("2026-12-22")
