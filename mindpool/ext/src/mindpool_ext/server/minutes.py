"""Feishu Minutes (妙记), read with the employee's own authorization.

Listing or reading a person's minutes needs that person's Feishu sign-in, not the
company app's: the employee connects their Feishu account once on the company
server's web page, and from then on a work-mode project can bring in a minute's
transcript by its link. Tokens are sealed in the database; the employee can
disconnect at any time, and deleting their data removes them.

The Feishu addresses come from ``MINDPOOL_FEISHU_BASE`` (tests) or the public site.
"""

from __future__ import annotations

import os
import re
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from .docsources import feishu_app
from .store import now

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_feishu_users (
        user_id            BIGINT PRIMARY KEY,
        open_id            TEXT NOT NULL DEFAULT '',
        name               TEXT NOT NULL DEFAULT '',
        access_token       TEXT NOT NULL,
        refresh_token      TEXT NOT NULL DEFAULT '',
        expires_at         BIGINT NOT NULL,
        refresh_expires_at BIGINT NOT NULL DEFAULT 0,
        scope              TEXT NOT NULL DEFAULT '',
        connected_at       BIGINT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_feishu_states (
        state      TEXT PRIMARY KEY,
        user_id    BIGINT NOT NULL,
        expires_at BIGINT NOT NULL
    )""",
)
SCOPES = "minutes:minutes:readonly minutes:minutes.transcript:export offline_access"
CALLBACK_PATH = "/api/mindpool/feishu/callback"
PAGE_PATH = "/mindpool/feishu"
STATE_SECONDS = 600
MAX_TEXT = 2_000_000
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class MinutesError(Exception):
    def __init__(self, message: str, code: str = "minutes_error", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _base() -> str:
    return os.environ.get("MINDPOOL_FEISHU_BASE", "").rstrip("/") or "https://open.feishu.cn"


def _accounts() -> str:
    return os.environ.get("MINDPOOL_FEISHU_BASE", "").rstrip("/") or "https://accounts.feishu.cn"


def minute_token(link: str) -> str:
    """The minute's token from its link (…feishu.cn/minutes/<token>) or the bare token."""
    raw = link.strip()
    m = re.search(r"/minutes/([A-Za-z0-9_-]+)", raw)
    token = m.group(1) if m else raw
    if not _TOKEN.match(token):
        raise MinutesError("这不是飞书妙记的链接，请复制妙记页面地址栏里的链接")
    return token


async def _json(resp: httpx.Response, where: str) -> dict[str, Any]:
    try:
        data = resp.json()
    except ValueError as exc:
        raise MinutesError(f"{where}：飞书返回的不是 JSON（HTTP {resp.status_code}）") from exc
    if not isinstance(data, dict):
        raise MinutesError(f"{where}：飞书返回的格式不对")
    code = data.get("code", 0)
    if resp.status_code >= 400 or code not in (0, None):
        msg = data.get("msg") or data.get("error_description") or data.get("error") or ""
        raise MinutesError(f"{where}：{msg or 'HTTP ' + str(resp.status_code)}（{code}）")
    return data


class Minutes:
    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._db = rt.server.services.db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    # connection
    def app_ready(self) -> bool:
        app_id, secret = feishu_app(self.rt)
        return bool(app_id and secret)

    def connection(self, user_id: int) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM mindpool_feishu_users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return dict(row) if row else None

    def status(self, user_id: int) -> dict[str, Any]:
        c = self.connection(user_id)
        expired = False
        if c is not None and int(c["expires_at"]) < now():
            refresh_gone = 0 < int(c["refresh_expires_at"]) < now()
            expired = not c["refresh_token"] or refresh_gone
        return {
            "app_ready": self.app_ready(),
            "connected": c is not None,
            "name": (c or {}).get("name", ""),
            "connected_at": (c or {}).get("connected_at", 0),
            "expired": expired,
        }

    def authorize_url(self, user_id: int, redirect_uri: str) -> str:
        app_id, _ = feishu_app(self.rt)
        if not app_id:
            raise MinutesError("公司还没有配置飞书应用，请联系管理员", "no_app", 409)
        state = secrets.token_urlsafe(24)
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_feishu_states WHERE expires_at < ?", (now(),))
            conn.execute(
                "INSERT INTO mindpool_feishu_states(state, user_id, expires_at) VALUES (?, ?, ?)",
                (state, user_id, now() + STATE_SECONDS),
            )
        query = urlencode(
            {
                "client_id": app_id,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "scope": SCOPES,
                "state": state,
            }
        )
        return f"{_accounts()}/open-apis/authen/v1/authorize?{query}"

    def _take_state(self, state: str) -> int | None:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT user_id, expires_at FROM mindpool_feishu_states WHERE state = ?", (state,)
            ).fetchone()
            conn.execute("DELETE FROM mindpool_feishu_states WHERE state = ?", (state,))
        if row is None or int(dict(row)["expires_at"]) < now():
            return None
        return int(dict(row)["user_id"])

    async def finish(self, code: str, state: str, redirect_uri: str) -> int:
        """Exchange the code from Feishu's sign-in page and keep the person's tokens."""
        user_id = self._take_state(state)
        if user_id is None:
            raise MinutesError("授权已过期，请回到页面重新连接")
        app_id, secret = feishu_app(self.rt)
        if not app_id:
            raise MinutesError("公司还没有配置飞书应用", "no_app", 409)
        data = await _json(
            await self.rt.http().post(
                f"{_base()}/open-apis/authen/v2/oauth/token",
                json={
                    "grant_type": "authorization_code",
                    "client_id": app_id,
                    "client_secret": secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            ),
            "飞书授权",
        )
        name, open_id = await self._who(str(data.get("access_token") or ""))
        self._keep(user_id, data, name=name, open_id=open_id)
        return user_id

    async def _who(self, token: str) -> tuple[str, str]:
        try:
            info = await _json(
                await self.rt.http().get(
                    f"{_base()}/open-apis/authen/v1/user_info",
                    headers={"Authorization": f"Bearer {token}"},
                ),
                "飞书账号",
            )
        except (MinutesError, httpx.HTTPError):
            return "", ""
        d = info.get("data") or {}
        return str(d.get("name") or ""), str(d.get("open_id") or "")

    def _keep(self, user_id: int, data: dict[str, Any], **who: str) -> None:
        access = str(data.get("access_token") or "")
        if not access:
            raise MinutesError("飞书没有返回令牌")
        seal = self.rt.orgsync._seal
        t = now()
        refresh = str(data.get("refresh_token") or "")
        old = self.connection(user_id) or {}
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_feishu_users WHERE user_id = ?", (user_id,))
            conn.execute(
                "INSERT INTO mindpool_feishu_users(user_id, open_id, name, access_token, "
                "refresh_token, expires_at, refresh_expires_at, scope, connected_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    who.get("open_id") or old.get("open_id", ""),
                    who.get("name") or old.get("name", ""),
                    seal(access),
                    seal(refresh) if refresh else "",
                    t + int(data.get("expires_in") or 7200) - 60,
                    t + int(data.get("refresh_token_expires_in") or 0) if refresh else 0,
                    str(data.get("scope") or ""),
                    int(old.get("connected_at") or t),
                ),
            )

    def disconnect(self, user_id: int) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM mindpool_feishu_users WHERE user_id = ?", (user_id,))
            return bool(cur.rowcount)

    async def _token(self, user_id: int) -> str:
        c = self.connection(user_id)
        if c is None:
            raise MinutesError(
                "还没有连接你的飞书账号：请在公司服务器网页的“飞书妙记”里连接一次",
                "feishu_not_connected",
                409,
            )
        unseal = self.rt.orgsync._unseal
        if int(c["expires_at"]) > now():
            return str(unseal(c["access_token"]))
        if not c["refresh_token"] or 0 < int(c["refresh_expires_at"]) < now():
            raise MinutesError(
                "飞书授权已过期：请在公司服务器网页的“飞书妙记”里重新连接",
                "feishu_not_connected",
                409,
            )
        app_id, secret = feishu_app(self.rt)
        data = await _json(
            await self.rt.http().post(
                f"{_base()}/open-apis/authen/v2/oauth/token",
                json={
                    "grant_type": "refresh_token",
                    "client_id": app_id,
                    "client_secret": secret,
                    "refresh_token": unseal(c["refresh_token"]),
                },
            ),
            "飞书续期",
        )
        self._keep(user_id, data)
        return str(data["access_token"])

    async def transcript(self, user_id: int, link: str) -> dict[str, Any]:
        """The minute's title and its transcript as text, read as the person."""
        token = minute_token(link)
        access = await self._token(user_id)
        head = {"Authorization": f"Bearer {access}"}
        http = self.rt.http()
        info = await _json(
            await http.get(f"{_base()}/open-apis/minutes/v1/minutes/{token}", headers=head),
            "读取妙记",
        )
        minute = (info.get("data") or {}).get("minute") or {}
        resp = await http.get(
            f"{_base()}/open-apis/minutes/v1/minutes/{token}/transcript",
            headers=head,
            params={"need_speaker": "true", "need_timestamp": "true", "file_format": "txt"},
        )
        if resp.status_code >= 400 or resp.headers.get("content-type", "").startswith(
            "application/json"
        ):
            await _json(resp, "导出妙记文字")
            raise MinutesError("导出妙记文字：飞书没有返回内容")
        text = resp.content[:MAX_TEXT].decode("utf-8", errors="replace")
        return {
            "token": token,
            "title": str(minute.get("title") or "飞书妙记"),
            "url": str(minute.get("url") or ""),
            "created": int(str(minute.get("create_time") or "0") or 0) // 1000 or int(time.time()),
            "text": text,
        }
