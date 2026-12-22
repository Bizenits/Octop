"""Batch 12: organization sync, leavers, the device's quick check and system health."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from mindpool_ext.server.health import client_versions, health
from mindpool_ext.server.org_routes import config_epoch
from mindpool_ext.server.orgsync import (
    Directory,
    DirectoryError,
    FileDirectory,
    LocalUser,
    OrgDepartment,
    OrgPerson,
    OrgSyncSettings,
    plan_sync,
    read_dingtalk,
    read_feishu,
    read_wecom,
)
from mindpool_ext.server.runtime import ServerRuntime

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.user_group_members import UserGroupMemberRepo
from octop.infra.db.repos.user_groups import UserGroupRepo
from octop.infra.db.repos.users import UserRepo

ORG = {
    "departments": [
        {"id": "1", "name": "全公司"},
        {"id": "10", "name": "研发中心", "parent": "1"},
        {"id": "11", "name": "后端组", "parent": "10"},
        {"id": "20", "name": "销售部", "parent": "1"},
    ],
    "people": [
        {"id": "a", "name": "阿明", "email": "a@corp.cn", "departments": ["11"]},
        {"id": "b", "name": "小白", "username": "bai", "departments": ["20"], "manager": "a"},
        {"id": "c", "name": "陈", "email": "c@corp.cn", "departments": ["11", "20"]},
        {"id": "x", "name": "没登录过", "email": "x@corp.cn", "departments": ["20"]},
    ],
}


class _Manager:
    def __init__(self, repo):
        self.repo = repo
        self.disabled = []

    async def disable(self, username):
        row = self.repo.get_by_username(username)
        self.repo.set_disabled(row.id, True)
        self.disabled.append(username)


@pytest.fixture
def rt(tmp_path):
    db = SqlitePool(tmp_path / "o.db")
    run_migrations(db)
    users = UserRepo(db)
    ids = {}
    for name, email in (
        ("amin", "a@corp.cn"),
        ("bai", ""),
        ("chen", "c@corp.cn"),
        ("dong", "d@corp.cn"),
    ):
        ids[name] = users.create(username=name, role="user", display_name=name, email=email or None)
    services = SimpleNamespace(
        db=db,
        user_repo=users,
        user_group_repo=UserGroupRepo(db),
        user_group_member_repo=UserGroupMemberRepo(db),
        provider_repo=SimpleNamespace(list_all=lambda: []),
        sso_repo=SimpleNamespace(get_by_kind=lambda kind: None),
    )
    services.repos = services
    server = SimpleNamespace(services=services, config=SimpleNamespace(default_timezone="UTC"))
    server.user_manager = _Manager(users)
    rt = ServerRuntime(server)
    for part in (
        rt.store,
        rt.releases,
        rt.departments.store,
        rt.alerts,
        rt.admin_log,
        rt.knowledge_log,
        rt.privacy,
        rt.twins,
        rt.dlp,
        rt.spot_checks,
        rt.orgsync,
        rt.analyzer.store,
        rt.cluster,
    ):
        part.ensure_schema()
    rt.dlp.seed()
    rt.ids = ids
    return rt


def _enroll(rt, user_id, version="1.5.0", mode="work"):
    code, user_code, _ = rt.store.start_enrollment(
        {"name": "pc", "client_version": version, "mode": mode}, ""
    )
    rt.store.decide_enrollment(user_code, user_id, True)
    _, device, _ = rt.store.poll_enrollment(code, "")
    return device


def test_paths_and_matching():
    d = FileDirectory.model_validate(ORG).directory()
    assert d.paths()["11"] == "全公司/研发中心/后端组"
    users = [
        LocalUser(1, "amin", "A@corp.cn", False, ()),
        LocalUser(2, "bai", "", False, ()),
        LocalUser(3, "chen", "", False, ("c",)),
    ]
    plan = plan_sync(d, users, {}, {}, OrgSyncSettings())
    assert plan.matched == {"a": 1, "b": 2, "c": 3}
    assert [p.id for p in plan.unmatched] == ["x"]
    assert plan.members["11"] == {1, 3} and plan.members["20"] == {2, 3}
    assert len(plan.create_groups) == 4 and not plan.leavers


def test_a_loop_in_the_directory_does_not_hang():
    d = Directory([OrgDepartment("1", "甲", "2"), OrgDepartment("2", "乙", "1")])
    assert set(d.paths().values()) == {"乙/甲", "甲/乙"}


def test_too_many_leavers_holds_the_run():
    users = [LocalUser(i, f"u{i}", f"u{i}@c", False, ()) for i in range(1, 11)]
    links = {("person", f"p{i}"): (str(i), "") for i in range(1, 11)}
    few = Directory(people=[OrgPerson(f"p{i}", email=f"u{i}@c") for i in range(1, 10)])
    plan = plan_sync(few, users, links, {}, OrgSyncSettings())
    assert plan.leavers == {10: "已不在目录里"} and not plan.held
    half = Directory(people=[OrgPerson(f"p{i}", email=f"u{i}@c") for i in range(1, 6)])
    assert plan_sync(half, users, links, {}, OrgSyncSettings()).held
    assert plan_sync(Directory(), users, links, {}, OrgSyncSettings()).held


def test_sync_creates_groups_moves_people_and_finds_leavers(rt):
    s = rt.orgsync
    s.save_settings(OrgSyncSettings(source="file", group_prefix=""), 1)
    rt.server.services.user_group_repo.create(name="全公司/销售部", description="手工建的")
    manual = rt.server.services.user_group_repo.create(name="手工组", description="")
    rt.server.services.user_group_member_repo.add(manual.user_group_id, rt.ids["dong"])
    s.upload(FileDirectory.model_validate(ORG), 1)

    preview = asyncio.run(s.run(dry_run=True))
    assert preview["status"] == "ok" and preview["summary"]["matched"] == 3
    assert not s.synced_groups()  # a preview changes nothing

    done = asyncio.run(s.run(dry_run=False))
    assert done["status"] == "ok", done
    groups = {g.name: g.user_group_id for g in rt.server.services.user_group_repo.list_all()}
    assert "全公司/销售部（同步）" in groups  # the hand-made group keeps its name
    members = rt.server.services.user_group_member_repo
    assert set(members.user_ids_for_group(groups["全公司/研发中心/后端组"])) == {
        rt.ids["amin"],
        rt.ids["chen"],
    }
    assert members.user_ids_for_group(manual.user_group_id) == [rt.ids["dong"]]  # untouched

    # bai leaves the directory, chen is marked as left, a department is renamed
    org = json.loads(json.dumps(ORG))
    org["people"] = [p for p in org["people"] if p["id"] != "b"]
    org["people"][1]["active"] = False
    org["departments"][2]["name"] = "服务端组"
    s.upload(FileDirectory.model_validate(org), 1)
    again = asyncio.run(s.run(dry_run=False))
    assert again["summary"]["leavers"] == 2 and again["summary"]["rename_groups"]
    found = {x["user_id"]: x for x in s.leavers()}
    assert set(found) == {rt.ids["bai"], rt.ids["chen"]}
    assert all(x["status"] == "pending" for x in found.values())
    assert set(members.user_ids_for_group(groups["全公司/研发中心/后端组"])) == {rt.ids["amin"]}
    assert rt.server.services.user_group_repo.get(groups["全公司/研发中心/后端组"]).name == (
        "全公司/研发中心/服务端组"
    )


def test_offboarding_closes_everything(rt):
    device = _enroll(rt, rt.ids["bai"])
    with rt.store._db.transaction() as conn:
        conn.execute(
            "INSERT INTO mindpool_twins(user_id, name, created_at, updated_at) VALUES (?, ?, 1, 1)",
            (rt.ids["bai"], "分身"),
        )
    summary = asyncio.run(rt.orgsync.offboard(rt.ids["bai"], rt.ids["amin"], by=1))
    assert summary["account"] == "disabled" and summary["devices"] == 1
    assert summary["twin"] == "handed"
    assert rt.store.get_device(device.device_id).status == "revoked"
    assert rt.server.services.user_repo.get(rt.ids["bai"]).disabled
    row = next(x for x in rt.orgsync.leavers() if x["user_id"] == rt.ids["bai"])
    assert row["status"] == "done" and row["successor_id"] == rt.ids["amin"]
    with pytest.raises(DirectoryError):
        asyncio.run(rt.orgsync.offboard(rt.ids["chen"], rt.ids["bai"], by=1))  # successor left


def test_handle_mode_offboards_in_the_sync(rt):
    rt.orgsync.save_settings(
        OrgSyncSettings(source="file", leavers="handle", max_leaver_percent=50), 1
    )
    rt.orgsync.upload(FileDirectory.model_validate(ORG), 1)
    asyncio.run(rt.orgsync.run(dry_run=False))
    org = json.loads(json.dumps(ORG))
    org["people"][1]["active"] = False
    rt.orgsync.upload(FileDirectory.model_validate(org), 1)
    out = asyncio.run(rt.orgsync.run(dry_run=False))
    assert out["summary"]["handled"] == 1
    assert rt.server.services.user_repo.get(rt.ids["bai"]).disabled


def test_secret_is_sealed_and_never_shown(rt, monkeypatch):
    from mindpool_ext.server import orgsync

    monkeypatch.setattr(orgsync.OrgSync, "_seal", lambda self, p: "enc:" + p[::-1])
    monkeypatch.setattr(orgsync.OrgSync, "_unseal", lambda self, p: p[4:][::-1])
    s = rt.orgsync
    s.save_settings(OrgSyncSettings(source="feishu", app={"app_id": "cli", "app_secret": "top"}), 1)
    assert s.public_settings()["app"] == {"app_id": "cli", "has_secret": True}
    assert s.settings().app.app_secret == "enc:pot"
    s.save_settings(OrgSyncSettings(source="feishu", app={"app_id": "cli"}), 1)  # keeps it
    assert s.app_credentials(s.settings()) == ("cli", "top")


def _mock(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_dingtalk_reader():
    def handler(req):
        p = req.url.path
        if p == "/gettoken":
            return httpx.Response(200, json={"errcode": 0, "access_token": "T"})
        body = json.loads(req.content or b"{}")
        if p.endswith("department/listsub"):
            subs = {1: [{"dept_id": 2, "name": "研发"}], 2: []}
            return httpx.Response(200, json={"errcode": 0, "result": subs[body["dept_id"]]})
        users = {
            2: [
                {
                    "userid": "u1",
                    "unionid": "un1",
                    "name": "甲",
                    "dept_id_list": [2],
                    "active": True,
                }
            ],
            1: [],
        }
        return httpx.Response(
            200, json={"errcode": 0, "result": {"list": users[body["dept_id"]], "has_more": False}}
        )

    d = asyncio.run(read_dingtalk(_mock(handler), "k", "s"))
    assert d.paths()["2"] == "全公司/研发"
    assert d.people[0].subjects == ("un1", "u1") and d.people[0].departments == ("2",)


def test_feishu_reader_pages_and_resigned():
    def handler(req):
        p = req.url.path
        if p.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "T"})
        assert req.headers["authorization"] == "Bearer T"
        if "departments" in p:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "open_department_id": "od1",
                                "name": "市场",
                                "parent_department_id": "0",
                            }
                        ]
                    },
                },
            )
        dep = req.url.params["department_id"]
        page = req.url.params.get("page_token")
        items = {
            ("0", None): [
                {"open_id": "o1", "union_id": "n1", "name": "甲", "department_ids": ["od1"]}
            ],
            ("od1", None): [{"open_id": "o2", "name": "乙", "status": {"is_resigned": True}}],
        }.get((dep, page), [])
        more = dep == "od1" and page is None
        data = {"items": items, "has_more": more, "page_token": "p2"}
        return httpx.Response(200, json={"code": 0, "data": data})

    d = asyncio.run(read_feishu(_mock(handler), "a", "s"))
    assert {p.id: p.active for p in d.people} == {"o1": True, "o2": False}
    assert d.paths()["od1"] == "全公司/市场"


def test_wecom_reader_and_errors():
    def handler(req):
        p = req.url.path
        if p.endswith("gettoken"):
            return httpx.Response(200, json={"errcode": 0, "access_token": "T"})
        if p.endswith("department/list"):
            return httpx.Response(
                200,
                json={
                    "errcode": 0,
                    "department": [
                        {"id": 1, "name": "公司", "parentid": 0},
                        {"id": 2, "name": "财务", "parentid": 1},
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "errcode": 0,
                "userlist": [
                    {"userid": "w1", "name": "甲", "department": [2], "status": 1},
                    {"userid": "w2", "name": "乙", "department": [2], "status": 5},
                ],
            },
        )

    d = asyncio.run(read_wecom(_mock(handler), "c", "s"))
    assert {p.id: p.active for p in d.people} == {"w1": True, "w2": False}

    def refuse(req):
        return httpx.Response(200, json={"errcode": 40001, "errmsg": "invalid credential"})

    with pytest.raises(DirectoryError, match="invalid credential"):
        asyncio.run(read_wecom(_mock(refuse), "c", "s"))


def test_failed_sync_is_logged_and_changes_nothing(rt):
    rt.orgsync.save_settings(OrgSyncSettings(source="file"), 1)
    out = asyncio.run(rt.orgsync.run(dry_run=False))
    assert out["status"] == "failed" and "上传" in out["error"]
    assert any(a["scope"] == "system" for a in rt.alerts.list())


def test_epoch_moves_with_settings_and_departments(rt):
    uid = rt.ids["amin"]
    a = config_epoch(rt, uid)
    group = rt.server.services.user_group_repo.create(name="新组", description="")
    rt.server.services.user_group_member_repo.add(group.user_group_id, uid)
    b = config_epoch(rt, uid)
    assert a != b and config_epoch(rt, rt.ids["dong"]) != b


def test_health_and_versions(rt):
    _enroll(rt, rt.ids["amin"], "1.5.0")
    _enroll(rt, rt.ids["chen"], "1.4.0")
    rt.releases.create("1.5.0", "", False, 1)
    rt.releases.update("1.5.0", published=True)
    v = client_versions(rt)
    assert v["latest"] == "1.5.0" and v["older_than_latest"] == 1
    h = health(rt)
    keys = {c["key"]: c["level"] for c in h["checks"]}
    assert keys["models"] == "error" and keys["dlp"] == "warn" and h["level"] == "error"


def test_product_version(monkeypatch):
    from mindpool_ext.version import product_version

    product_version.cache_clear()
    monkeypatch.setenv("MINDPOOL_VERSION", "1.6.0")
    assert product_version() == "1.6.0"
    product_version.cache_clear()
    monkeypatch.delenv("MINDPOOL_VERSION")
    # a source checkout reads mindpool/VERSION
    assert product_version().count(".") >= 2 and product_version() != "0.1.0"
    product_version.cache_clear()
