"""Feishu Minutes read with the employee's own authorization (batch 17)."""

from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from mindpool_ext.server.minutes import MinutesError, minute_token
from mindpool_ext.server.orgsync import SETTINGS_NAME, OrgSyncSettings
from test_collab import rt  # noqa: F401


def test_minute_token_from_a_link():
    assert minute_token("https://acme.feishu.cn/minutes/obcnq3b9jl72l83w4f149w9c?from=x") == (
        "obcnq3b9jl72l83w4f149w9c"
    )
    assert minute_token("obcnq3b9jl72l83w4f149w9c") == "obcnq3b9jl72l83w4f149w9c"
    with pytest.raises(MinutesError):
        minute_token("https://acme.feishu.cn/docx/../../etc")
    with pytest.raises(MinutesError):
        minute_token("随便一段话")


def _feishu(seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        path = req.url.path
        if path == "/open-apis/authen/v2/oauth/token":
            body = json.loads(req.content)
            if body["grant_type"] == "authorization_code":
                assert body["code"] == "the-code" and body["client_secret"] == "app-secret"
                return httpx.Response(200, json={
                    "code": 0, "access_token": "u-1", "expires_in": 7200,
                    "refresh_token": "r-1", "refresh_token_expires_in": 86400 * 30,
                    "scope": "minutes:minutes:readonly",
                })  # fmt: skip
            assert body["refresh_token"] == "r-1"
            return httpx.Response(200, json={"code": 0, "access_token": "u-2", "expires_in": 7200})
        if path == "/open-apis/authen/v1/user_info":
            return httpx.Response(200, json={"code": 0, "data": {"name": "白", "open_id": "ou_1"}})
        if path == "/open-apis/minutes/v1/minutes/obcnminute0001":
            return httpx.Response(200, json={"code": 0, "data": {"minute": {
                "title": "周会 12/22", "url": "https://acme.feishu.cn/minutes/obcnminute0001",
                "create_time": "1797900000000",
            }}})  # fmt: skip
        if path == "/open-apis/minutes/v1/minutes/obcnminute0001/transcript":
            return httpx.Response(
                200,
                content="白：本周先把报价发出去。\n陈：好的。".encode(),
                headers={"content-type": "text/plain; charset=utf-8"},
            )
        if path.startswith("/open-apis/minutes/v1/minutes/"):
            return httpx.Response(403, json={"code": 2091005, "msg": "permission deny"})
        return httpx.Response(404, json={"code": 404, "msg": "no"})

    return httpx.MockTransport(handler)


def test_connect_read_refresh_and_disconnect(rt, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MINDPOOL_FEISHU_BASE", "https://feishu.test")
    monkeypatch.setattr(rt.orgsync, "_seal", lambda s: "enc:" + s[::-1])
    monkeypatch.setattr(rt.orgsync, "_unseal", lambda s: s[4:][::-1] if s.startswith("enc:") else s)
    rt.minutes.ensure_schema()
    uid = 2
    # No company app: the employee is told to ask the admin.
    with pytest.raises(MinutesError) as e:
        rt.minutes.authorize_url(uid, "https://ai.example.com/cb")
    assert e.value.code == "no_app"
    s = OrgSyncSettings(source="feishu")
    s.app.app_id, s.app.app_secret = "cli_app", "enc:" + "app-secret"[::-1]
    rt.store.put_policy(s.model_dump(), 1, name=SETTINGS_NAME)
    assert rt.minutes.status(uid) == {
        "app_ready": True, "connected": False, "name": "", "connected_at": 0, "expired": False,
    }  # fmt: skip

    url = rt.minutes.authorize_url(uid, "https://ai.example.com/cb")
    q = parse_qs(urlsplit(url).query)
    assert q["client_id"] == ["cli_app"] and "minutes:minutes:readonly" in q["scope"][0]
    seen: list[httpx.Request] = []
    client = httpx.AsyncClient(transport=_feishu(seen))
    monkeypatch.setattr(rt, "http", lambda: client)

    # A state that was never handed out, or used twice, is refused.
    with pytest.raises(MinutesError):
        asyncio.run(rt.minutes.finish("the-code", "made-up", "https://ai.example.com/cb"))
    assert asyncio.run(rt.minutes.finish("the-code", q["state"][0], "https://ai.example.com/cb"))
    with pytest.raises(MinutesError):
        asyncio.run(rt.minutes.finish("the-code", q["state"][0], "https://ai.example.com/cb"))
    st = rt.minutes.status(uid)
    assert st["connected"] and st["name"] == "白"
    stored = rt.minutes.connection(uid)
    assert stored["access_token"] != "u-1" and stored["access_token"].startswith("enc:")

    got = asyncio.run(rt.minutes.transcript(uid, "https://acme.feishu.cn/minutes/obcnminute0001"))
    assert got["title"] == "周会 12/22" and "报价" in got["text"]
    assert seen[-1].headers["authorization"] == "Bearer u-1"
    # A minute the person cannot open.
    with pytest.raises(MinutesError, match="permission deny"):
        asyncio.run(rt.minutes.transcript(uid, "obcnothers0001"))

    # Expired: the refresh token gets a new one.
    with rt.server.services.db.transaction() as conn:
        conn.execute("UPDATE mindpool_feishu_users SET expires_at = 1 WHERE user_id = ?", (uid,))
    asyncio.run(rt.minutes.transcript(uid, "obcnminute0001"))
    assert seen[-1].headers["authorization"] == "Bearer u-2"

    # Someone who never connected is told how; disconnecting removes the tokens.
    with pytest.raises(MinutesError) as e:
        asyncio.run(rt.minutes.transcript(3, "obcnminute0001"))
    assert e.value.code == "feishu_not_connected"
    assert rt.minutes.disconnect(uid) and rt.minutes.connection(uid) is None
