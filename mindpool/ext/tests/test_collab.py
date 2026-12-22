"""Batch 15: archives, team space, read-only links, server jobs, document sources."""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from mindpool_ext.server import collab as collab_mod
from mindpool_ext.server import ops as ops_mod
from mindpool_ext.server.collab import CollabError, JobBody, JobSchedule, clean_path, next_run
from mindpool_ext.server.docsources import (
    SourceBody,
    SourceDoc,
    SourceError,
    parse_propfind,
    read_feishu_folder,
    read_feishu_tasks,
    read_feishu_wiki,
    read_webdav,
    tasks_markdown,
)
from mindpool_ext.server.runtime import ServerRuntime
from mindpool_ext.server.store import now

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.user_group_members import UserGroupMemberRepo
from octop.infra.db.repos.user_groups import UserGroupRepo
from octop.infra.db.repos.users import UserRepo


@pytest.fixture
def rt(tmp_path, monkeypatch):
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    db = SqlitePool(tmp_path / "c.db")
    run_migrations(db)
    users = UserRepo(db)
    ids = {
        n: users.create(username=n, role="user", display_name=n) for n in ("amin", "bai", "chen")
    }
    groups, members = UserGroupRepo(db), UserGroupMemberRepo(db)
    bases = {"kb1": SimpleNamespace(id="kb1", name="制度库", owner_user_id=1)}
    services = SimpleNamespace(
        db=db,
        user_repo=users,
        user_group_repo=groups,
        user_group_member_repo=members,
        provider_repo=SimpleNamespace(list_all=lambda: []),
        knowledge_repo=SimpleNamespace(
            list_all=lambda: list(bases.values()), get_base=lambda i: bases.get(i)
        ),
        sso_repo=SimpleNamespace(get_by_kind=lambda kind: None),
    )
    services.repos = services
    server = SimpleNamespace(services=services, config=SimpleNamespace(default_timezone="UTC"))
    rt = ServerRuntime(server)
    for part in (
        rt.store,
        rt.departments.store,
        rt.alerts,
        rt.admin_log,
        rt.knowledge_log,
        rt.dlp,
        rt.ops,
        rt.collab,
        rt.docsources,
        rt.analyzer.store,
        rt.cluster,
    ):
        part.ensure_schema()
    rt.dlp.seed()
    for gid, name in (("sales", "销售部"), ("dev", "研发部")):
        groups.create(name=name, description=None, user_group_id=gid)
    for uid in (ids["amin"], ids["bai"]):
        members.add("sales", uid)
    members.add("dev", ids["chen"])
    rt.ids = ids
    return rt


def _f(path, text):
    return {"path": path, "data": base64.b64encode(text.encode()).decode()}


def test_clean_path():
    assert clean_path("报告/周报.docx") == "报告/周报.docx"
    assert clean_path("/abs/x.md") == "abs/x.md"
    assert clean_path("a\\b.txt") == "a/b.txt"
    for bad in ("../x", "a/../../x", ".git/config", "", "./"):
        assert clean_path(bad) == ""


def test_archive_team_and_reading(rt):
    me, mate, other = rt.ids["amin"], rt.ids["bai"], rt.ids["chen"]
    a = rt.collab.create_archive(
        user_id=me, title="周报", files=[_f("报告/周报.md", "进展"), _f("数据.csv", "a,b")],
        project_name="报表", team=True,
    )  # fmt: skip
    assert a["team"] and a["group_ids"] == ["sales"] and a["groups"] == ["销售部"]
    assert [f["path"] for f in a["files"]] == ["报告/周报.md", "数据.csv"] and a["size"] == 9
    assert rt.collab.can_read(a, me) and rt.collab.can_read(a, mate)
    assert not rt.collab.can_read(a, other)
    assert [x["id"] for x in rt.collab.team(mate)] == [a["id"]]
    assert rt.collab.team(other) == []
    assert rt.collab.file(a, 0) == ("报告/周报.md", "进展".encode())
    with pytest.raises(CollabError):
        rt.collab.file(a, 5)
    rt.collab.note_view(a, mate, "archive-open")
    rt.collab.note_view(a, me, "archive-open")  # the owner is not logged
    views = rt.store.list_record_views()
    assert [(v["viewer_id"], v["record_id"]) for v in views] == [(mate, f"archive:{a['id']}")]
    b = rt.collab.set_team(a["id"], me, False)
    assert not b["team"] and not rt.collab.can_read(b, mate)
    with pytest.raises(CollabError):
        rt.collab.set_team(a["id"], mate, True)  # not the owner
    with pytest.raises(CollabError):
        rt.collab.set_team(
            rt.collab.create_archive(user_id=rt.ids["chen"], title="x", files=[_f("a.md", "x")])[
                "id"
            ],
            rt.ids["amin"],
            True,
        )


def test_archive_limits(rt, monkeypatch):
    with pytest.raises(CollabError, match="没有选"):
        rt.collab.create_archive(user_id=1, title="x", files=[])
    with pytest.raises(CollabError, match="文件名"):
        rt.collab.create_archive(user_id=1, title="x", files=[_f("../x.md", "x")])
    with pytest.raises(CollabError, match="文件名"):
        rt.collab.create_archive(user_id=1, title="x", files=[_f("a.md", "x"), _f("a.md", "y")])
    monkeypatch.setattr(collab_mod, "MAX_FILE_BYTES", 3)
    with pytest.raises(CollabError, match="超过"):
        rt.collab.create_archive(user_id=1, title="x", files=[_f("a.md", "four")])
    assert not any(rt.collab.root.iterdir()) if rt.collab.root.exists() else True


def test_links_expire_and_revoke(rt):
    me, other = rt.ids["amin"], rt.ids["chen"]
    a = rt.collab.create_archive(user_id=me, title="方案", files=[_f("方案.md", "x")])
    with pytest.raises(CollabError):
        rt.collab.make_link(a["id"], other, 7)
    token = rt.collab.make_link(a["id"], me, 7)
    assert token.startswith("mpa_")
    got = rt.collab.by_link(token)
    assert got["id"] == a["id"]
    rt.collab.note_view(got, other, "archive-link", token)
    mine = rt.collab.mine(me)[0]
    assert mine["links"][0]["active"] and mine["links"][0]["views"] == 1
    with rt.server.services.db.transaction() as conn:
        conn.execute("UPDATE mindpool_archive_links SET expires_at = ?", (now() - 1,))
    with pytest.raises(CollabError) as e:
        rt.collab.by_link(token)
    assert e.value.status == 410
    t2 = rt.collab.make_link(a["id"], me, 500)  # clamped to 90 days
    assert rt.collab.revoke_links(a["id"], me) == 2  # the expired one too
    with pytest.raises(CollabError):
        rt.collab.by_link(t2)
    with pytest.raises(CollabError):
        rt.collab.by_link("mpa_nope")


def test_delete_and_purge(rt):
    me = rt.ids["amin"]
    a = rt.collab.create_archive(user_id=me, title="a", files=[_f("a.md", "x")])
    b = rt.collab.create_archive(user_id=me, title="b", files=[_f("b.md", "y")])
    with pytest.raises(CollabError):
        rt.collab.delete(a["id"], rt.ids["bai"])
    rt.collab.delete(a["id"], me)
    assert not (rt.collab.root / a["id"]).exists()
    with rt.server.services.db.transaction() as conn:  # as an erasure does
        conn.execute("DELETE FROM mindpool_archives WHERE id = ?", (b["id"],))
    assert rt.collab.purge_orphans() == 1 and not (rt.collab.root / b["id"]).exists()


def test_next_run():
    tz = ZoneInfo("Asia/Jakarta")
    fri = datetime(2026, 12, 25, 10, 0, tzinfo=tz)  # a Friday
    assert next_run(JobSchedule(kind="weekdays", time="09:00"), fri) == datetime(
        2026, 12, 28, 9, 0, tzinfo=tz
    )
    assert next_run(JobSchedule(kind="daily", time="18:30"), fri) == datetime(
        2026, 12, 25, 18, 30, tzinfo=tz
    )
    assert next_run(JobSchedule(kind="weekly", time="08:00", weekday=0), fri).weekday() == 0
    assert next_run(JobSchedule(kind="hours", every_hours=6), fri) == datetime(
        2026, 12, 25, 16, 0, tzinfo=tz
    )


def test_job_runs_with_knowledge_into_team_space(rt, monkeypatch):
    provider = SimpleNamespace(name="corp", api_key="k", base_url="http://m/v1", kind="openai")
    monkeypatch.setattr(rt, "provider_rows", lambda: [provider])
    rt.analyzer.save_settings(
        rt.analyzer.settings().model_copy(update={"provider": "corp", "model": "m1"}), 1
    )
    asked = []

    async def fake_ask(http, prov, model, system, question):
        asked.append(question)
        return "今日要点：一、二、三"

    async def fake_search(user_id, query, k=5, *, via):
        return f"【做法】报销流程（id: k1）\n先提交发票 {query}"

    sent = []

    async def fake_broadcast(text):
        sent.append(text)
        return []

    monkeypatch.setattr(ops_mod, "ask_model", fake_ask)
    monkeypatch.setattr(rt.knowledge, "search", fake_search)
    monkeypatch.setattr(rt.alerts, "broadcast", fake_broadcast)
    job = rt.collab.save_job(
        JobBody(
            name="每日简报", prompt="总结今天要注意的制度", use_knowledge=True,
            knowledge_query="报销", group_ids=["sales"], robots=True,
        ),
        1,
    )  # fmt: skip
    assert job["next_at"] > now() and job["schedule"]["kind"] == "weekdays"
    out = asyncio.run(rt.collab.run_job(job, "manual"))
    assert out["status"] == "ok" and out["archive_id"]
    assert "先提交发票 报销" in asked[0]
    space = rt.collab.team(rt.ids["bai"])
    assert space[0]["source"] == "job" and space[0]["user_label"] == ""
    assert rt.collab.file(space[0], 0)[1].decode() == "今日要点：一、二、三"
    assert sent == ["【每日简报】\n今日要点：一、二、三"]
    runs = rt.collab.job_runs(job["id"])
    assert runs[0]["status"] == "ok" and runs[0]["output"].startswith("今日要点")
    assert rt.collab.jobs()[0]["last"]["status"] == "ok"
    # Due jobs run from the loop and move to their next time.
    with rt.server.services.db.transaction() as conn:
        conn.execute("UPDATE mindpool_jobs SET next_at = 1")
    assert asyncio.run(rt.collab.run_due()) == 1
    assert rt.collab.jobs()[0]["next_at"] > now()
    rt.collab.delete_job(job["id"])
    assert rt.collab.jobs() == []


def test_job_without_model_fails_and_alerts(rt):
    job = rt.collab.save_job(JobBody(name="x", prompt="y"), 1)

    async def go():
        return await rt.collab.run_job(job, "manual")

    out = asyncio.run(go())
    assert out["status"] == "error" and "模型" in out["error"]
    assert any("定时任务「x」失败" in a["label"] for a in rt.alerts.list())


# ── document sources ────────────────────────────────────────────────────────


PROPFIND = b"""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:">
 <d:response><d:href>/dav/docs/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
 <d:response><d:href>/dav/docs/%E5%88%B6%E5%BA%A6.md</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>12</d:getcontentlength><d:getetag>"e1"</d:getetag></d:prop></d:propstat></d:response>
 <d:response><d:href>/dav/docs/sub/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
 <d:response><d:href>/dav/docs/logo.png</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>5</d:getcontentlength></d:prop></d:propstat></d:response>
 <d:response><d:href>/dav/docs/.hidden.md</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>5</d:getcontentlength></d:prop></d:propstat></d:response>
</d:multistatus>"""
SUB = b"""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:">
 <d:response><d:href>/dav/docs/sub/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
 <d:response><d:href>/dav/docs/sub/a.pdf</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>3</d:getcontentlength><d:getlastmodified>Tue, 22 Dec 2026 10:00:00 GMT</d:getlastmodified></d:prop></d:propstat></d:response>
</d:multistatus>"""


def test_parse_propfind():
    rows = parse_propfind(PROPFIND, "http://dav.corp/dav/docs/")
    assert rows[1]["href"] == "/dav/docs/制度.md" and rows[1]["version"] == '"e1"'
    assert rows[2]["folder"]


def _dav(handler_log):
    def handler(request):
        handler_log.append(
            (request.method, request.url.path, request.headers.get("authorization", ""))
        )
        if request.method == "PROPFIND":
            return httpx.Response(
                207, content=SUB if request.url.path.endswith("sub/") else PROPFIND
            )
        return httpx.Response(200, content=b"file:" + request.url.path.encode())

    return httpx.MockTransport(handler)


def test_read_webdav():
    log = []

    async def go():
        async with httpx.AsyncClient(transport=_dav(log)) as http:
            docs = await read_webdav(http, "http://dav.corp/dav/docs", "u", "p")
            return docs, await docs[0].fetch()

    docs, body = asyncio.run(go())
    assert [d.path for d in docs] == ["制度.md", "sub/a.pdf"]
    assert docs[1].version.isdigit()
    assert body == "file:/dav/docs/制度.md".encode()
    assert all(a.startswith("Basic ") for _, _, a in log)


def _feishu():
    def handler(request):
        p, q = request.url.path, request.url.params
        if p.endswith("/drive/v1/files") and q.get("folder_token") == "root":
            return httpx.Response(200, json={"code": 0, "data": {"files": [
                {"token": "d1", "name": "报销制度", "type": "docx", "modified_time": "100"},
                {"token": "f1", "name": "sub", "type": "folder"},
                {"token": "s1", "name": "表", "type": "sheet"},
            ]}})  # fmt: skip
        if p.endswith("/drive/v1/files"):
            return httpx.Response(200, json={"code": 0, "data": {"files": [
                {"token": "u1", "name": "手册.pdf", "type": "file", "modified_time": "200"},
                {"token": "u2", "name": "图.png", "type": "file"},
            ]}})  # fmt: skip
        if "/raw_content" in p:
            return httpx.Response(
                200, json={"code": 0, "data": {"content": "全文 " + p.split("/")[-2]}}
            )
        if p.endswith("/download"):
            return httpx.Response(200, content=b"%PDF")
        if p.endswith("/nodes") and not q.get("parent_node_token"):
            return httpx.Response(200, json={"code": 0, "data": {"items": [
                {"node_token": "n1", "obj_token": "o1", "obj_type": "docx", "title": "入职", "has_child": True, "obj_edit_time": "5"},
            ]}})  # fmt: skip
        if p.endswith("/nodes"):
            return httpx.Response(200, json={"code": 0, "data": {"items": [
                {"node_token": "n2", "obj_token": "o2", "obj_type": "docx", "title": "IT 账号", "has_child": False},
            ]}})  # fmt: skip
        if p.endswith("/tasklists/g1"):
            return httpx.Response(200, json={"code": 0, "data": {"tasklist": {"name": "上线清单"}}})
        if p.endswith("/tasklists/g1/tasks"):
            return httpx.Response(200, json={"code": 0, "data": {"items": [
                {"summary": "准备发布说明", "due": {"timestamp": "1798000000000"}, "completed_at": "0",
                 "members": [{"role": "assignee", "name": "阿明"}]},
                {"summary": "回归测试", "completed_at": "1797000000000"},
            ]}})  # fmt: skip
        return httpx.Response(404, json={"code": 1, "msg": "nope"})

    return httpx.MockTransport(handler)


def test_read_feishu_sources():
    async def go():
        async with httpx.AsyncClient(transport=_feishu()) as http:
            folder = await read_feishu_folder(http, "t", "root")
            wiki = await read_feishu_wiki(http, "t", "sp")
            tasks = await read_feishu_tasks(http, "t", "g1")
            return folder, wiki, tasks, await folder[0].fetch(), await tasks[0].fetch()

    folder, wiki, tasks, text, md = asyncio.run(go())
    assert [(d.external_id, d.path) for d in folder] == [
        ("docx:d1", "报销制度.md"),
        ("file:u1", "sub/手册.pdf"),
    ]
    assert text == "全文 d1".encode()
    assert [d.path for d in wiki] == ["入职.md", "入职/IT 账号.md"]
    assert tasks[0].path == "上线清单.md"
    assert "- [ ] 准备发布说明（截止" in md.decode() and "负责 阿明" in md.decode()
    assert "- [x] 回归测试" in md.decode()


def test_tasks_markdown_without_tasks():
    assert tasks_markdown("空清单", []) == "# 空清单\n\n"


def test_source_settings_and_sync(rt, monkeypatch):
    with pytest.raises(SourceError, match="知识库"):
        rt.docsources.save(SourceBody(name="x", kind="webdav", kb_id="nope", url="http://d"))
    with pytest.raises(SourceError, match="http"):
        rt.docsources.save(SourceBody(name="x", kind="webdav", kb_id="kb1", url="ftp://d"))
    with pytest.raises(SourceError, match="填写"):
        rt.docsources.save(SourceBody(name="x", kind="feishu_folder", kb_id="kb1"))
    monkeypatch.setattr(rt.orgsync, "_seal", lambda s: "enc:" + s[::-1])
    monkeypatch.setattr(rt.orgsync, "_unseal", lambda s: s[4:][::-1] if s.startswith("enc:") else s)
    src = rt.docsources.save(
        SourceBody(name="内网文档", kind="webdav", kb_id="kb1", url="http://dav.corp/dav/docs",
                   username="u", password="secret", prefix="内网")
    )  # fmt: skip
    assert src["has_password"] and "password" not in src and src["kb_name"] == "制度库"
    # Saving again without a password keeps the stored one.
    rt.docsources.save(
        SourceBody(name="内网文档2", kind="webdav", kb_id="kb1", url="http://dav.corp/dav/docs", username="u", prefix="内网"),
        src["id"],
    )  # fmt: skip
    assert rt.docsources._raw(src["id"])[1].password == "enc:terces"

    store: dict[str, tuple[str, bytes]] = {}
    calls = []
    version = {"a": "1"}

    def put(kb_id, path, content):
        doc_id = f"doc{len(calls)}"
        calls.append(("put", path))
        store[doc_id] = (path, content)
        return doc_id

    def delete(kb_id, doc_id):
        calls.append(("del", doc_id))
        store.pop(doc_id, None)

    async def read(body):
        assert body.password == "enc:terces"

        async def fetch_a():
            return b"A" + version["a"].encode()

        async def fetch_b():
            return b"B"

        docs = [SourceDoc("dav:a.md", "a.md", version["a"], fetch_a)]
        if version["a"] == "1":
            docs.append(SourceDoc("dav:b.md", "b.md", "1", fetch_b))
        return docs

    monkeypatch.setattr(rt.docsources, "_put_doc", put)
    monkeypatch.setattr(rt.docsources, "_delete_doc", delete)
    indexed = []
    monkeypatch.setattr(rt.docsources, "_index", lambda kb_id, doc_id: indexed.append(doc_id))
    monkeypatch.setattr(rt.docsources, "read", read)
    first = asyncio.run(rt.docsources.sync(src["id"]))
    assert (first["added"], first["updated"], first["removed"]) == (2, 0, 0)
    assert sorted(p for p, _ in store.values()) == ["内网/a.md", "内网/b.md"]
    assert indexed == ["doc0", "doc1"]
    again = asyncio.run(rt.docsources.sync(src["id"]))
    assert (again["added"], again["updated"], again["removed"]) == (0, 0, 0)
    version["a"] = "2"  # a changed, b gone
    third = asyncio.run(rt.docsources.sync(src["id"]))
    assert (third["added"], third["updated"], third["removed"]) == (0, 1, 1)
    assert sorted(store.values()) == [("内网/a.md", b"A2")]
    listed = rt.docsources.sources()[0]
    assert listed["documents"] == 1 and listed["last_status"] == "ok"
    assert rt.docsources.delete(src["id"], remove_documents=True) == 1 and store == {}
    assert rt.docsources.sources() == []


def test_sync_failure_is_recorded(rt, monkeypatch):
    src = rt.docsources.save(
        SourceBody(name="飞书", kind="feishu_folder", kb_id="kb1", folder_token="root")
    )
    out = asyncio.run(rt.docsources.sync(src["id"]))
    assert out["status"] == "failed" and "飞书应用" in out["error"]
    assert rt.docsources.sources()[0]["last_status"] == "failed"
    assert json.loads(json.dumps(rt.docsources.sources()[0]["last_counts"]))["found"] == 0
