"""The operation log, the knowledge access log and the company's total quota."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient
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
from mindpool_ext.server.admin_log import ADMIN_PREFIX, install_admin_log, setting_defaults
from mindpool_ext.server.changes import note, note_changes
from mindpool_ext.server.company_knowledge import cited_documents
from mindpool_ext.server.departments import DepartmentConfig, PolicyOverride
from mindpool_ext.server.policy import WorkPolicy
from test_departments import rt  # noqa: F401

STRINGS = Path(__file__).parents[2] / "theme/src/i18nCompany.ts"


@pytest.fixture
def client(rt):  # noqa: F811
    app = FastAPI()
    admin = APIRouter(prefix=ADMIN_PREFIX)

    @admin.put("/departments/{group_id}")
    def put_department(group_id: str, quota: int) -> None:  # sync: runs in a thread
        config = DepartmentConfig(
            managers=[2],
            monthly_token_quota=quota,
            work=PolicyOverride(daily_token_quota=5),
        )
        rt.departments.store.put(group_id, config, 1)

    @admin.put("/policy")
    async def put_policy() -> None:
        body = WorkPolicy(daily_token_quota=9, notice_text="new words").model_dump()
        rt.store.put_policy(body, 1)

    @admin.patch("/knowledge/{kid}")
    async def patch_knowledge(kid: str) -> None:
        note_changes({}, {"title": "并购计划", "group_ids": ["g1", "gone"]})

    @admin.post("/refused")
    async def refused() -> None:
        note("x", 1)
        raise HTTPException(422)

    app.include_router(admin)
    install_admin_log(app, rt)

    @app.middleware("http")
    async def sign_in(request, call_next):
        request.state.octop_user = SimpleNamespace(id=1)
        return await call_next(request)

    return TestClient(app)


def test_every_successful_change_is_logged_with_what_changed(client, rt):  # noqa: F811
    assert client.put(f"{ADMIN_PREFIX}/departments/g1?quota=100").status_code == 200
    assert client.put(f"{ADMIN_PREFIX}/policy").status_code == 200
    assert client.post(f"{ADMIN_PREFIX}/refused").status_code == 422
    rt.departments.store.put("g2", DepartmentConfig(monthly_token_quota=1), 1)  # no request

    log = rt.admin_log.list()
    assert log["total"] == 2 and log["people"] == [{"id": 1, "label": "u1"}]
    policy, department = sorted(log["rows"], key=lambda r: r["action"], reverse=True)
    assert policy["action"] == "PUT /policy" and policy["user_label"] == "u1"
    # Against what the page showed before its first save; long texts are not copied.
    assert {c["field"]: (c["before"], c["after"]) for c in policy["changes"]} == {
        "daily_token_quota": (0, 9),
        "notice_text": ("…", "…"),
    }
    assert department["action"] == "PUT /departments/{group_id}"
    assert department["target"] == "销售部"
    assert {c["field"]: (c["before"], c["after"]) for c in department["changes"]} == {
        "managers": ("", "u2"),
        "monthly_token_quota": (0, 100),
        "work.daily_token_quota": (None, 5),
    }


def test_every_admin_change_has_a_name_on_the_page():
    names = set(re.findall(r'"((?:PUT|POST|PATCH|DELETE) [^"]*)":', STRINGS.read_text("utf-8")))
    missing = set()
    for module in (
        routes,
        department_routes,
        privacy_routes,
        mcp_routes,
        twin_routes,
        releases,
        compliance_routes,
        org_routes,
        ops_routes,
        collab_routes,
        reliability_routes,
    ):
        for route in module.admin.routes:
            for method in route.methods - {"GET", "HEAD"}:
                missing.add(f"{method} {route.path.removeprefix(ADMIN_PREFIX)}")
    assert missing - names == set()


def test_every_setting_has_a_name_on_the_page():
    def fields(settings):
        for key, value in settings.items():
            yield key
            if isinstance(value, dict):
                yield from fields(value)

    block = re.search(r"    fields: \{\n(.*?)\n    \}", STRINGS.read_text("utf-8"), re.S)
    names = set(re.findall(r"^\s+(\w+):", block.group(1), re.M))
    used = set(fields(DepartmentConfig().model_dump()))
    for name in (
        "default",
        "personal",
        "alerts",
        "analysis",
        "knowledge",
        "twins",
        "company",
        "dlp",
        "spotcheck",
        "duties",
        "admin_mfa",
    ):
        used |= set(fields(setting_defaults(name)))
    assert used - names == set()


def test_ids_become_names_only_when_the_log_is_read(client, rt):  # noqa: F811
    with rt.server.services.db.transaction() as conn:
        conn.execute("CREATE TABLE mindpool_knowledge (id TEXT, title TEXT)")
        conn.execute("INSERT INTO mindpool_knowledge VALUES ('k1', '并购计划')")
    assert client.patch(f"{ADMIN_PREFIX}/knowledge/k1").status_code == 200
    row = rt.admin_log.list()["rows"][0]
    assert row["target"] == "并购计划"
    assert {c["field"]: c["after"] for c in row["changes"]} == {
        "title": "…",
        "group_ids": ["销售部", "gone"],
    }
    with rt.server.services.db.connect() as conn:
        stored = dict(conn.execute("SELECT * FROM mindpool_admin_log").fetchone())
    assert "并购计划" not in str(stored)


def test_knowledge_log_hides_titles_of_refused_items(rt):  # noqa: F811
    with rt.server.services.db.transaction() as conn:
        conn.execute("CREATE TABLE mindpool_knowledge (id TEXT, title TEXT)")
        conn.execute("INSERT INTO mindpool_knowledge VALUES ('k1', '并购计划')")
    log = rt.knowledge_log
    log.add(user_id=2, via="work", action="search", items=["k1"], docs=["库 / a.md"], found=True)
    log.add(user_id=3, via="app", action="read", items=["k1"], found=False)
    mine = log.list(user_id=3)["rows"]
    assert [r["items"] for r in mine] == [["k1"]]
    everyone = log.list(for_admin=True)
    assert everyone["total"] == 2
    assert all(r["items"] == ["并购计划"] for r in everyone["rows"])
    assert [r["docs"] for r in log.list(user_id=2)["rows"]] == [["库 / a.md"]]
    with rt.server.services.db.transaction() as conn:
        conn.execute("UPDATE mindpool_knowledge_access SET ts = 1 WHERE user_id = 3")
    log.purge(30)
    assert log.list(for_admin=True)["total"] == 1


def test_documents_are_read_from_the_upstream_marker():
    from octop.infra.knowledge.citations import append_citations_marker

    cite = {"kb_id": "b", "kb_name": "制度", "doc_id": "d", "filename": "报销.md", "path": ""}
    assert cited_documents(append_citations_marker("text", [cite])) == ["制度 / 报销.md"]
    assert cited_documents("text") == [] and cited_documents("") == []


@pytest.mark.asyncio
async def test_company_total_counts_everyone_and_alerts_once(rt):  # noqa: F811
    rt.store.put_policy({"monthly_token_quota": 100}, 1, name="company")
    for user_id in (1, 3):
        rt.store.record_gateway_call(
            user_id=user_id,
            device_id=f"d{user_id}",
            model="m",
            provider="p",
            upstream_model="m",
            input_tokens=40,
            output_tokens=5,
            latency_ms=1,
            status="ok",
        )
        rt.check_quotas(user_id, "work")
        rt.check_quotas(user_id, "work")
    assert rt.store.company_tokens_since(rt.month_start()) == 90
    raised = [(a["scope"], a["threshold"], a["used"]) for a in rt.alerts.list()]
    assert raised == [("company", 80, 90)]
