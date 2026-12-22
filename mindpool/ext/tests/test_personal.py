"""Personal mode connected with a company account: bundle and grants."""

from __future__ import annotations

from mindpool_ext.server.policy import PersonalPolicy, WorkPolicy, build_bundle


def test_work_bundle_is_unchanged_by_personal_fields() -> None:
    b = build_bundle(WorkPolicy(), 1, [], "/gw", user_id=7)
    assert b["mode"] == "work"
    assert b["upload_records"] is True
    assert b["lock_model_settings"] is True


def test_personal_defaults_company_models_only_and_usage_only() -> None:
    p = PersonalPolicy()
    assert p.upload_records is False
    assert p.approval_tools == []
    b = build_bundle(p, 3, [], "/gw", user_id=7)
    assert b["mode"] == "personal"
    assert b["upload_records"] is False
    assert b["own_keys"] is False
    assert b["lock_model_settings"] is True
    assert "个人模式" in b["notice"]["text"]


def test_own_key_grants_per_person_or_everyone() -> None:
    p = PersonalPolicy(own_key_users=[7])
    assert build_bundle(p, 1, [], "/gw", user_id=7)["lock_model_settings"] is False
    assert build_bundle(p, 1, [], "/gw", user_id=8)["lock_model_settings"] is True
    everyone = PersonalPolicy(allow_own_keys=True)
    assert build_bundle(everyone, 1, [], "/gw", user_id=8)["own_keys"] is True


def _client_runtime(tmp_path, monkeypatch, role="personal"):
    from mindpool_ext.client.runtime import ClientRuntime

    monkeypatch.setenv("OCTOP_HOME", str(tmp_path))
    monkeypatch.setenv("MINDPOOL_ROLE", role)
    monkeypatch.setenv("MINDPOOL_SERVER_URL", "http://company.test")
    rt = ClientRuntime(server=None)
    rt.state.device_token = "mpd_x"
    rt.state.status = "enrolled"
    return rt


def test_first_sync_does_not_wait_on_a_freshly_booted_computer(tmp_path, monkeypatch):
    """monotonic() counts from boot: 20 s after boot the policy must still be fetched at once."""
    import asyncio

    from mindpool_ext.client import runtime

    rt = _client_runtime(tmp_path, monkeypatch)
    calls: list[str] = []

    def spy(name):
        async def call():
            calls.append(name)

        return call

    for name in ("sync_bundle", "check_status", "push_usage", "push_records", "sync_catalog"):
        monkeypatch.setattr(rt, name, spy(name))
    monkeypatch.setattr(runtime.time, "monotonic", lambda: 20.0)
    asyncio.run(rt._tick())
    assert calls == ["sync_bundle", "check_status", "push_usage", "push_records", "sync_catalog"]
    calls.clear()
    asyncio.run(rt._tick())
    assert calls == []  # intervals still apply
    rt.kick()
    asyncio.run(rt._tick())
    assert calls == ["sync_bundle"]


def test_setting_the_server_keeps_the_mode(tmp_path, monkeypatch):
    """Personal mode must not turn into work mode when its server address is set."""
    import asyncio
    import json
    from types import SimpleNamespace

    from mindpool_ext.client.routes import ServerBody, set_server

    rt = _client_runtime(tmp_path, monkeypatch)
    monkeypatch.delenv("MINDPOOL_SERVER_URL")
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(mindpool_client=rt)))
    asyncio.run(set_server(ServerBody(server_url="https://ai.example.com"), request, None))
    saved = json.loads((tmp_path / "mindpool" / "config.json").read_text(encoding="utf-8"))
    assert saved == {"role": "personal", "server_url": "https://ai.example.com"}


def test_own_key_usage_is_told_apart_from_company_models():
    from mindpool_ext.client.runtime import uses_own_key

    company = {"fake-chat", "deepseek-ai/DeepSeek-V3"}
    assert uses_own_key("mine/fake-chat", company)
    assert not uses_own_key("mindpool-gateway/fake-chat", company)
    # The ledger keeps ids that already contain a slash, and bare ids after a failover.
    assert not uses_own_key("deepseek-ai/DeepSeek-V3", company)
    assert not uses_own_key("fake-chat", company)
    assert not uses_own_key("", company)


def test_usage_report_includes_own_key_usage(tmp_path):
    from mindpool_ext.server.store import MindpoolStore, now

    from octop.infra.db.pool import SqlitePool

    store = MindpoolStore(SqlitePool(tmp_path / "s.db"))
    store.ensure_schema()

    def event(i, ts, **payload):
        body = {"model": "mine/gpt", "input_tokens": 3, "output_tokens": 2, "total_tokens": 5}
        return {
            "local_id": f"usage:{i}",
            "ts": ts,
            "payload": {**body, "model_calls": 2, **payload},
        }

    t = now()
    store.add_events(
        user_id=7,
        device_id="d1",
        events=[
            event(1, t, own_key=True),
            event(2, t, own_key=True),
            event(3, t, own_key=False, model="mindpool-gateway/x"),  # the gateway metered it
            event(4, t - 90 * 86400, own_key=True),
        ],
    )
    rows = store.own_key_usage(t - 86400)
    assert [(r["user_id"], r["model"], r["calls"], r["total_tokens"]) for r in rows] == [
        (7, "mine/gpt", 4, 10)
    ]
    assert rows[0]["mode"] == "work"  # unknown device reads as work, as everywhere else


def test_turning_collection_on_never_uploads_earlier_turns(tmp_path, monkeypatch):
    """Turns from while the notice said "usage only" stay on the computer."""
    import asyncio
    from types import SimpleNamespace

    rt = _client_runtime(tmp_path, monkeypatch)
    rows = {"max": 10}
    monkeypatch.setattr(rt, "reader", lambda: SimpleNamespace(max_row_id=lambda: rows["max"]))
    monkeypatch.setattr(rt, "_max_usage_id", lambda: 0)

    async def post(*_a, **_k):
        return SimpleNamespace(status_code=200)

    rt._http = SimpleNamespace(post=post)
    asyncio.run(rt.confirm_notice(1))
    assert rt.state.records_cursor == 10
    rows["max"] = 25  # chats while collection is off; then the admin turns it on
    asyncio.run(rt.confirm_notice(2))
    assert rt.state.records_cursor == 25


def _relay_app(rt):
    from fastapi import FastAPI
    from mindpool_ext.client import relay

    app = FastAPI()
    app.state.mindpool_client = rt
    app.include_router(relay.router)
    return app


def _relay_post(rt):
    import asyncio

    import httpx

    async def go():
        transport = httpx.ASGITransport(app=_relay_app(rt), client=("127.0.0.1", 1))
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            return await c.post(
                "/api/mindpool/client/relay/v1/chat/completions",
                json={"model": "m"},
                headers={"authorization": f"Bearer {rt.state.relay_secret}"},
            )

    return asyncio.run(go())


def test_relay_refusals_are_final_and_say_why(tmp_path, monkeypatch):
    """Experts retry 409/423/428/429 for a minute, and show 403 as a bad API key; 400 does neither."""
    import httpx

    rt = _client_runtime(tmp_path, monkeypatch)
    rt.state.bundle = {"notice": {"version": 1, "text": "x"}}
    r = _relay_post(rt)
    assert (r.status_code, r.json()["error"]["code"]) == (400, "notice_pending")

    rt.state.notice_confirmed = 1

    async def ticket(*_a, **_k):
        return "mpt_x"

    monkeypatch.setattr(rt, "ticket_for", ticket)
    quota = httpx.MockTransport(
        lambda _: httpx.Response(
            400, json={"error": {"code": "quota_exceeded", "message": "今天的 AI 额度已用完"}}
        )
    )
    rt._relay_http = httpx.AsyncClient(transport=quota)
    r = _relay_post(rt)
    assert (r.status_code, r.json()["error"]["code"]) == (400, "quota_exceeded")
    assert r.json()["error"]["message"] == "今天的 AI 额度已用完"

    # The model provider's own rate limit is still worth a retry.
    busy = httpx.MockTransport(lambda _: httpx.Response(429, json={"error": {"code": "busy"}}))
    rt._relay_http = httpx.AsyncClient(transport=busy)
    assert _relay_post(rt).status_code == 429


def test_own_models_are_asked_for_token_counts(tmp_path, monkeypatch):
    """Upstream leaves counts off for custom addresses, and then there is nothing to report."""
    import asyncio
    import json
    from types import SimpleNamespace

    def row(i, name, kind, extra):
        return SimpleNamespace(
            id=i, name=name, kind=kind, enabled=True, extra_json=extra and json.dumps(extra)
        )

    rows = [
        row(1, "mine", "openai", {"display_name": "My", "stream_usage": False}),
        row(2, "bare", "openai", None),
        row(3, "on", "openai", {"stream_usage": True}),
        row(4, "claude", "anthropic", None),
        row(5, "mindpool-gateway", "openai", {"stream_usage": True}),
    ]
    updates, reloaded = {}, []
    repo = SimpleNamespace(
        list_all=lambda: rows,
        update=lambda i, **kw: updates.update({i: json.loads(kw["extra_json"])}),
    )

    async def changed(provider_name=None):
        reloaded.append(provider_name)

    rt = _client_runtime(tmp_path, monkeypatch)
    rt.server = SimpleNamespace(
        services=SimpleNamespace(provider_repo=repo),
        app_runtime=SimpleNamespace(agent_registry=SimpleNamespace(on_provider_changed=changed)),
    )
    rt.state.bundle = {"lock_model_settings": True}
    asyncio.run(rt.meter_own_models())
    assert updates == {}
    rt.state.bundle = {"lock_model_settings": False}
    asyncio.run(rt.meter_own_models())
    assert updates == {1: {"display_name": "My", "stream_usage": True}, 2: {"stream_usage": True}}
    assert reloaded == ["mine", "bare"]
