"""Batch 16: daily totals, model channels, several instances, record bodies outside the database."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from mindpool_ext.server import blobstore
from mindpool_ext.server.blobstore import Blobs, StorageError, StorageSettings, sign_v4
from mindpool_ext.server.channels import Breaker, channels
from mindpool_ext.server.cluster import Cluster
from mindpool_ext.server.policy import ModelRoute, WorkPolicy, _public_route, resolve_routes
from mindpool_ext.server.runtime import ServerRuntime
from mindpool_ext.server.store import now

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.user_group_members import UserGroupMemberRepo
from octop.infra.db.repos.user_groups import UserGroupRepo
from octop.infra.db.repos.users import UserRepo


@pytest.fixture(autouse=True)
def _no_store():
    yield
    blobstore.activate(None)


@pytest.fixture
def rt(tmp_path, monkeypatch):
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    db = SqlitePool(tmp_path / "r.db")
    run_migrations(db)
    users = UserRepo(db)
    ids = {n: users.create(username=n, role="user", display_name=n) for n in ("amin", "bai")}
    services = SimpleNamespace(
        db=db,
        user_repo=users,
        user_group_repo=UserGroupRepo(db),
        user_group_member_repo=UserGroupMemberRepo(db),
        provider_repo=SimpleNamespace(list_all=lambda: []),
    )
    services.repos = services
    server = SimpleNamespace(services=services, config=SimpleNamespace(default_timezone="UTC"))
    rt = ServerRuntime(server)
    for part in (
        rt.store,
        rt.cluster,
        rt.alerts,
        rt.admin_log,
        rt.privacy,
        rt.analyzer.store,
        rt.dlp,
    ):
        part.ensure_schema()
    monkeypatch.setattr(rt.orgsync, "_seal", lambda s: "enc:" + s)
    monkeypatch.setattr(rt.orgsync, "_unseal", lambda s: s[4:] if s.startswith("enc:") else s)
    rt.ids = ids
    return rt


# ── S3 signature ────────────────────────────────────────────────────────────


def test_sign_v4_matches_the_aws_example():
    # "GET Object" example of the AWS signature version 4 documentation.
    empty = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    auth = sign_v4(
        "GET",
        "https://examplebucket.s3.amazonaws.com/test.txt",
        {
            "Host": "examplebucket.s3.amazonaws.com",
            "Range": "bytes=0-9",
            "x-amz-content-sha256": empty,
            "x-amz-date": "20130524T000000Z",
        },
        empty,
        access_key="AKIAIOSFODNN7EXAMPLE",
        secret_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        region="us-east-1",
        amz_date="20130524T000000Z",
    )
    assert auth == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, "
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )


# ── stores ──────────────────────────────────────────────────────────────────


def test_files_store(tmp_path):
    b = Blobs(StorageSettings(kind="files", directory=str(tmp_path / "bodies")))
    b.check()
    b.put("records/2026-12/x.json", b"{}")
    assert b.get("records/2026-12/x.json") == b"{}"
    b.delete("records/2026-12/x.json")
    with pytest.raises(StorageError):
        b.get("records/2026-12/x.json")
    with pytest.raises(StorageError):
        b.put("../../escape", b"x")
    assert not Blobs(StorageSettings()).external


def _record(rid, text="写周报", ts=None):
    return {
        "record_id": rid,
        "ts": ts or now(),
        "level": "full",
        "question": text,
        "answer": "好的",
    }


def test_bodies_outside_the_database(rt, tmp_path):
    folder = tmp_path / "bodies"
    rt.storage.save(StorageSettings(kind="files", directory=str(folder)), 1)
    me = rt.ids["amin"]
    rt.store.add_records(user_id=me, device_id="d1", records=[_record("r1"), _record("r2")])
    with rt.server.services.db.connect() as conn:
        raw = dict(conn.execute("SELECT body FROM mindpool_records WHERE id = 'd1:r1'").fetchone())[
            "body"
        ]
    assert blobstore.ref_of(raw).startswith("records/")
    assert len(list(folder.rglob("*.json"))) == 2
    rec = rt.store.get_record("d1:r1")
    assert rec["question"] == "写周报" and rec["answer"] == "好的"
    assert rt.storage.counts() == {"records": 2, "outside": 2, "inside": 0}
    # Analysis reads the stored bodies too.
    assert {r["question"] for r in rt.analyzer.store.pending_records(10)} == {"写周报"}
    # Deleting a person's data removes the stored bodies.
    assert rt.store.drop_record_bodies(me) == 2
    assert list(folder.rglob("*.json")) == []


def test_retention_removes_stored_bodies(rt, tmp_path):
    folder = tmp_path / "bodies"
    rt.storage.save(StorageSettings(kind="files", directory=str(folder)), 1)
    old = now() - 400 * 86400
    rt.store.add_records(
        user_id=rt.ids["amin"], device_id="d1", records=[_record("old", ts=old), _record("new")]
    )
    assert rt.store.purge_records(365) == 1
    assert len(list(folder.rglob("*.json"))) == 1


def test_storage_settings_check_and_migration(rt, tmp_path):
    rt.store.add_records(
        user_id=rt.ids["amin"], device_id="d1", records=[_record("a"), _record("b")]
    )
    with pytest.raises(StorageError, match="绝对路径"):
        rt.storage.save(StorageSettings(kind="files", directory="relative"), 1)
    with pytest.raises(StorageError, match="试写失败"):
        rt.storage.save(StorageSettings(kind="s3", endpoint="http://127.0.0.1:1", bucket="b"), 1)
    folder = tmp_path / "bodies"
    out = rt.storage.save(StorageSettings(kind="files", directory=str(folder)), 1)
    assert out["kind"] == "files" and "secret_key" not in out
    assert rt.storage.counts()["inside"] == 2

    async def move(to):
        rt.storage.start_migration(to)
        for _ in range(100):
            await asyncio.sleep(0.01)
            if not rt.storage.migration["running"]:
                break

    asyncio.run(move("store"))
    assert rt.storage.migration["moved"] == 2 and rt.storage.counts()["outside"] == 2
    assert rt.store.get_record("d1:a")["question"] == "写周报"
    # Back to the database: the old folder is still read from, then emptied.
    rt.storage.save(StorageSettings(kind="db"), 1)
    assert rt.store.get_record("d1:b")["answer"] == "好的"
    asyncio.run(move("db"))
    assert rt.storage.counts() == {"records": 2, "outside": 0, "inside": 2}
    assert list(folder.rglob("*.json")) == []
    with pytest.raises(StorageError):
        rt.storage.start_migration("store")


def test_missing_body_does_not_break_reading(rt, tmp_path):
    folder = tmp_path / "bodies"
    rt.storage.save(StorageSettings(kind="files", directory=str(folder)), 1)
    rt.store.add_records(user_id=1, device_id="d1", records=[_record("x")])
    for f in folder.rglob("*.json"):
        f.unlink()
    assert rt.store.get_record("d1:x")["missing_body"] is True


# ── model channels ──────────────────────────────────────────────────────────


def test_breaker_trips_and_recovers():
    b = Breaker()
    for _ in range(2):
        b.fail("a", "boom", at=100)
    assert b.available("a", at=100)
    b.fail("a", "boom", at=100)
    assert not b.available("a", at=130) and b.available("a", at=161)
    view = b.view()[0]
    assert view["provider"] == "a" and view["tripped"] == 1 and view["last_error"] == "boom"
    b.fail("c", "x")
    b.ok("c")
    assert b.states["c"].failures == 0


def test_channels_order():
    route = {
        "id": "main", "provider": "a", "model": "m",
        "fallbacks": [{"provider": "b", "model": "m"}, {"provider": "a", "model": "m"}],
    }  # fmt: skip
    b = Breaker()
    assert [(c["provider"], c["fallback"]) for c in channels(route, b)] == [
        ("a", False),
        ("b", True),
    ]
    for _ in range(3):
        b.fail("a", "down")
    assert [c["provider"] for c in channels(route, b)] == ["b", "a"]


def test_routes_carry_fallbacks_but_devices_never_see_them(monkeypatch):
    from mindpool_ext.server import policy as policy_mod

    monkeypatch.setattr(
        policy_mod,
        "server_chat_models",
        lambda rows: [
            {"provider_name": "a", "model": "m"},
            {"provider_name": "b", "model": "m"},
        ],
    )
    p = WorkPolicy(
        models=[
            ModelRoute(
                id="main", provider="a", model="m",
                fallbacks=[{"provider": "b", "model": "m"}, {"provider": "gone", "model": "x"}],
            )
        ]
    )  # fmt: skip
    route = resolve_routes(p, [])[0]
    assert route["fallbacks"] == [{"provider": "b", "model": "m"}]
    assert "fallbacks" not in _public_route(route) and "provider" not in _public_route(route)


# ── several instances ───────────────────────────────────────────────────────


def test_leases_rate_and_heartbeat(rt):
    db = rt.server.services.db
    a, b = Cluster(db, "a"), Cluster(db, "b")
    assert a.lead("analysis", 60) and a.lead("analysis", 60)
    assert not b.lead("analysis", 60)
    with db.transaction() as conn:
        conn.execute("UPDATE mindpool_leases SET expires_at = ?", (now() - 1,))
    assert b.lead("analysis", 60) and not a.lead("analysis", 60)
    b.release("analysis")
    assert a.lead("analysis", 60)
    assert [x["holder"] for x in a.leases()] == ["a"]
    assert [a.hit("u1"), b.hit("u1"), a.hit("u2")] == [1, 2, 1]
    a.heartbeat("1.10.0", "host-a")
    b.heartbeat("1.10.0", "host-b")
    assert {(i["id"], i["alive"]) for i in a.instances()} == {("a", True), ("b", True)}


# ── daily totals ────────────────────────────────────────────────────────────


def _call(rt, user_id, tokens, device="d1", dept="", day=""):
    rt.store.record_gateway_call(
        user_id=user_id, device_id=device, model="m", provider="p", upstream_model="m",
        input_tokens=tokens, output_tokens=0, latency_ms=1, status="ok",
        department_id=dept, day=day,
    )  # fmt: skip


def test_daily_totals_and_backfill(rt):
    me, other = rt.ids["amin"], rt.ids["bai"]
    _call(rt, me, 100, dept="g1")
    _call(rt, me, 50, dept="g1")
    _call(rt, other, 7, dept="g2", day="2026-01-01")
    today = rt.today()
    assert rt.store.daily_tokens(today, user_id=me, mode="work") == 150
    assert rt.store.daily_tokens(today, department_id="g1") == 150
    assert rt.store.daily_tokens("2026-01-01") == 157
    assert rt.store.daily_tokens(today) == 150
    # A server that upgrades from 1.9 fills the totals from the call log once.
    with rt.server.services.db.transaction() as conn:
        conn.execute("DELETE FROM mindpool_usage_daily")
    assert rt.store.backfill_daily(rt.day_of) >= 2
    assert rt.store.daily_tokens(today, user_id=me) == 150
    assert rt.store.backfill_daily(rt.day_of) == 0


def test_secret_key_is_never_shown(rt, tmp_path):
    rt.storage.save(StorageSettings(kind="files", directory=str(tmp_path / "b")), 1)
    view = rt.storage.public()
    assert "secret_key" not in view and view["has_secret"] is False
    assert json.loads(json.dumps(view))["kind"] == "files"


def test_gateway_failure_alert_once_per_hour(rt):
    from mindpool_ext.server.alerts import AlertSettings
    from mindpool_ext.server.health import gateway_alert

    for i in range(30):
        rt.store.record_gateway_call(
            user_id=1,
            device_id="d",
            model="m",
            provider="p",
            upstream_model="m",
            input_tokens=1,
            output_tokens=1,
            latency_ms=10,
            status="http_500" if i < 9 else "ok",
        )
    found = gateway_alert(rt, "2026-12-22T10")
    assert found is not None
    aid, text = found
    assert aid == "gateway-failures:2026-12-22T10" and "9 / 30" in text
    # A higher line, or fewer calls than needed, raises nothing.
    rt.store.put_policy(AlertSettings(failure_percent=50).model_dump(), 1, name="alerts")
    assert gateway_alert(rt, "2026-12-22T10") is None
    rt.store.put_policy(AlertSettings(failure_min_calls=100).model_dump(), 1, name="alerts")
    assert gateway_alert(rt, "2026-12-22T10") is None
    rt.store.put_policy(AlertSettings(failure_percent=0).model_dump(), 1, name="alerts")
    assert gateway_alert(rt, "2026-12-22T10") is None
