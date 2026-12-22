"""Company knowledge search and the OAuth sign-in for other AI apps."""

from __future__ import annotations

import base64
import hashlib

import pytest
from mindpool_ext.server.company_knowledge import rank_items, terms
from mindpool_ext.server.oauth import OAuthError, OAuthStore, check_redirect_uri, same_redirect

from octop.infra.db.pool import SqlitePool

VERIFIER = "v" * 50
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
)
CALLBACK = "http://127.0.0.1:5000/cb"


def item(iid, title, content, tags=()):
    return {"id": iid, "title": title, "content": content, "tags": list(tags), "kind": "practice"}


ITEMS = [
    item("a", "周报先写结论", "先写结论，再列数据和下周计划。", ["周报"]),
    item("b", "合同审批流程", "金额超过十万要法务和财务会签。", ["法务"]),
    item("c", "发布检查表", "发布前跑 make all，确认 CI 通过。"),
]


def test_search_finds_chinese_and_english_terms():
    assert terms("周报 CI") == {"周报": 1, "ci": 1}
    assert [i["id"] for i in rank_items(ITEMS, "周报怎么写", 5)] == ["a"]
    assert rank_items(ITEMS, "合同 审批", 5)[0]["id"] == "b"
    assert rank_items(ITEMS, "CI", 5)[0]["id"] == "c"
    assert rank_items(ITEMS, "食堂菜单", 5) == []
    assert rank_items(ITEMS, "，。！", 5) == []


@pytest.fixture
def store(tmp_path):
    s = OAuthStore(SqlitePool(tmp_path / "o.db"))
    s.ensure_schema()
    return s


def approve(store, user_id=7):
    client = store.register("Cursor", [CALLBACK])["client_id"]
    store.check_request(client, CALLBACK, "code", CHALLENGE, "S256")
    return client, store.issue_code(client, user_id, CALLBACK, CHALLENGE)


def test_code_then_tokens_then_rotation(store):
    client, code = approve(store)
    first = store.exchange_code(code, client, CALLBACK, VERIFIER)
    assert store.user_for_token(first["access_token"]) == 7
    assert store.user_for_token(first["refresh_token"]) is None
    second = store.refresh(first["refresh_token"], client)
    assert store.user_for_token(first["access_token"]) is None
    assert store.user_for_token(second["access_token"]) == 7
    # The first refresh token again: treated as stolen, the whole sign-in ends.
    with pytest.raises(OAuthError):
        store.refresh(first["refresh_token"], client)
    assert store.user_for_token(second["access_token"]) is None


def test_code_works_once_and_a_second_use_ends_the_sign_in(store):
    client, code = approve(store)
    tokens = store.exchange_code(code, client, CALLBACK, VERIFIER)
    with pytest.raises(OAuthError):
        store.exchange_code(code, client, CALLBACK, VERIFIER)
    assert store.user_for_token(tokens["access_token"]) is None


@pytest.mark.parametrize(
    ("redirect", "verifier"), [(CALLBACK, "w" * 50), ("http://127.0.0.1:5000/x", VERIFIER)]
)
def test_code_needs_the_right_verifier_and_address(store, redirect, verifier):
    client, code = approve(store)
    with pytest.raises(OAuthError):
        store.exchange_code(code, client, redirect, verifier)
    with pytest.raises(OAuthError):  # and is spent by the failed try
        store.exchange_code(code, client, CALLBACK, VERIFIER)


def test_code_is_bound_to_its_client(store):
    _, code = approve(store)
    other = store.register("Other", [CALLBACK])["client_id"]
    with pytest.raises(OAuthError):
        store.exchange_code(code, other, CALLBACK, VERIFIER)


def test_only_own_apps_can_be_disconnected(store):
    client, code = approve(store)
    tokens = store.exchange_code(code, client, CALLBACK, VERIFIER)
    (app,) = store.apps(7)
    assert app["name"] == "Cursor"
    assert not store.revoke_app(8, app["id"])
    assert store.revoke_app(7, app["id"])
    assert store.user_for_token(tokens["access_token"]) is None


def test_redirect_addresses():
    for ok in ("https://a.example/cb", CALLBACK, "cursor://anysphere.cursor/cb"):
        check_redirect_uri(ok)
    for bad in ("http://a.example/cb", "javascript:alert(1)", "https://", "", "https://a/#x"):
        with pytest.raises(OAuthError):
            check_redirect_uri(bad)
    assert same_redirect(CALLBACK, "http://127.0.0.1:61234/cb")
    assert not same_redirect(CALLBACK, "http://127.0.0.1:61234/other")
    assert not same_redirect("https://a.example/cb", "https://a.example:8443/cb")


def test_requests_without_pkce_are_refused(store):
    client = store.register("x", [CALLBACK])["client_id"]
    for challenge, method in (("", ""), (CHALLENGE, "plain"), ("short", "S256")):
        with pytest.raises(OAuthError):
            store.check_request(client, CALLBACK, "code", challenge, method)
