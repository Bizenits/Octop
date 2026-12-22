"""OAuth 2.1 sign-in for other AI apps that search company knowledge over MCP.

Public clients only: dynamic registration, authorization code with PKCE S256,
rotating refresh tokens. The person approves on the ``/mindpool/authorize``
page of this server. Tokens (``mpo_`` / ``mpo_r_``) open the knowledge MCP
endpoint and nothing else, and are stored as hashes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from typing import Any
from urllib.parse import urlencode, urlsplit

from octop.infra.utils.ulid import new_ulid

from .store import now

SCOPE = "knowledge.read"
CODE_TTL = 300
ACCESS_TTL = 3600
REFRESH_TTL = 30 * 24 * 3600
# Registration needs no sign-in, so unused clients are dropped and the total is capped.
UNUSED_CLIENT_TTL = 24 * 3600
MAX_CLIENTS = 2000
_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
_FORBIDDEN_SCHEMES = {"javascript", "data", "file", "vbscript", "about", "blob", "ftp", "ws", "wss"}

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_oauth_clients (
        client_id     TEXT PRIMARY KEY,
        name          TEXT NOT NULL,
        redirect_uris TEXT NOT NULL,
        created_at    BIGINT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_oauth_codes (
        code_hash    TEXT PRIMARY KEY,
        client_id    TEXT NOT NULL,
        user_id      BIGINT NOT NULL,
        redirect_uri TEXT NOT NULL,
        challenge    TEXT NOT NULL,
        expires_at   BIGINT NOT NULL,
        grant_id     TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_oauth_grants (
        id                 TEXT PRIMARY KEY,
        client_id          TEXT NOT NULL,
        user_id            BIGINT NOT NULL,
        access_hash        TEXT NOT NULL,
        access_expires_at  BIGINT NOT NULL,
        refresh_hash       TEXT NOT NULL,
        used_refresh       TEXT NOT NULL DEFAULT '',
        refresh_expires_at BIGINT NOT NULL,
        created_at         BIGINT NOT NULL,
        last_used_at       BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_grants_access ON mindpool_oauth_grants(access_hash)",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_grants_user ON mindpool_oauth_grants(user_id)",
)


class OAuthError(Exception):
    """An RFC 6749 error: ``code`` for the client, ``message`` for people."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _loopback(host: str | None) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


def check_redirect_uri(uri: str) -> None:
    """https, http on this computer, or an app's own scheme (``cursor://…``)."""
    parts = urlsplit(uri)
    scheme = parts.scheme.lower()
    ok = (
        bool(scheme)
        and len(uri) <= 500
        and not parts.fragment
        and scheme not in _FORBIDDEN_SCHEMES
        and (scheme != "https" or bool(parts.hostname))
        and (scheme != "http" or _loopback(parts.hostname))
    )
    if not ok:
        raise OAuthError("invalid_redirect_uri", "回调地址不被允许")


def same_redirect(registered: str, given: str) -> bool:
    """Exact match; a desktop app on this computer may use any port (RFC 8252)."""
    if registered == given:
        return True
    a, b = urlsplit(registered), urlsplit(given)
    return (
        a.scheme == b.scheme == "http"
        and _loopback(a.hostname)
        and a.hostname == b.hostname
        and (a.path, a.query) == (b.path, b.query)
        and not b.fragment
    )


class OAuthStore:
    def __init__(self, db: Any) -> None:
        self._db = db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    # ── clients ───────────────────────────────────────────────────────────

    def register(self, name: str, redirect_uris: list[str]) -> dict[str, Any]:
        if not redirect_uris or len(redirect_uris) > 10:
            raise OAuthError("invalid_redirect_uri", "需要 1 到 10 个回调地址")
        for uri in redirect_uris:
            check_redirect_uri(uri)
        client_id = f"mpc_{secrets.token_urlsafe(18)}"
        name = " ".join(name.split())[:80] or "未命名应用"
        t = now()
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_oauth_codes WHERE expires_at < ?", (t,))
            conn.execute("DELETE FROM mindpool_oauth_grants WHERE refresh_expires_at < ?", (t,))
            conn.execute(
                "DELETE FROM mindpool_oauth_clients WHERE created_at < ? AND client_id NOT IN "
                "(SELECT client_id FROM mindpool_oauth_grants)",
                (t - UNUSED_CLIENT_TTL,),
            )
            n = conn.execute("SELECT COUNT(*) AS n FROM mindpool_oauth_clients").fetchone()
            if int(dict(n)["n"]) >= MAX_CLIENTS:
                raise OAuthError("temporarily_unavailable", "登记的应用太多，请稍后再试", 503)
            conn.execute(
                "INSERT INTO mindpool_oauth_clients(client_id, name, redirect_uris, created_at) "
                "VALUES (?, ?, ?, ?)",
                (client_id, name, json.dumps(redirect_uris), t),
            )
        return {"client_id": client_id, "name": name, "redirect_uris": redirect_uris, "at": t}

    def client(self, client_id: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_oauth_clients WHERE client_id = ?", (client_id,)
            ).fetchone()
        return {**dict(r), "redirect_uris": json.loads(dict(r)["redirect_uris"])} if r else None

    # ── approval ──────────────────────────────────────────────────────────

    def check_request(
        self, client_id: str, redirect_uri: str, response_type: str, challenge: str, method: str
    ) -> dict[str, Any]:
        """The client of a valid authorization request. Errors are shown to the
        person and never sent to an unknown address."""
        client = self.client(client_id)
        if client is None:
            raise OAuthError("invalid_client", "这个应用没有登记，请在应用里重新连接")
        if not any(same_redirect(u, redirect_uri) for u in client["redirect_uris"]):
            raise OAuthError("invalid_redirect_uri", "回调地址和应用登记的不一致")
        if response_type != "code":
            raise OAuthError("unsupported_response_type", "只支持授权码方式")
        if method != "S256" or not _CHALLENGE.fullmatch(challenge):
            raise OAuthError("invalid_request", "应用没有使用 PKCE（S256）")
        return client

    def issue_code(self, client_id: str, user_id: int, redirect_uri: str, challenge: str) -> str:
        code = secrets.token_urlsafe(32)
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_oauth_codes(code_hash, client_id, user_id, redirect_uri, "
                "challenge, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
                (_hash(code), client_id, user_id, redirect_uri, challenge, now() + CODE_TTL),
            )
        return code

    # ── tokens ────────────────────────────────────────────────────────────

    def exchange_code(
        self, code: str, client_id: str, redirect_uri: str, verifier: str
    ) -> dict[str, Any]:
        bad = OAuthError("invalid_grant", "授权码无效或已过期")
        with self._db.transaction() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_oauth_codes WHERE code_hash = ?", (_hash(code),)
            ).fetchone()
            row = dict(r) if r else None
            if row is None or row["client_id"] != client_id:
                raise bad
            grant_id = new_ulid()
            # The update claims the code, so two exchanges at once cannot both win.
            claimed = conn.execute(
                "UPDATE mindpool_oauth_codes SET grant_id = ? WHERE code_hash = ? AND grant_id = ''",
                (grant_id, _hash(code)),
            )
            reused = not getattr(claimed, "rowcount", 0)
            if reused:
                conn.execute("DELETE FROM mindpool_oauth_grants WHERE id = ?", (row["grant_id"],))
            digest = hashlib.sha256(verifier.encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            valid = (
                not reused
                and int(row["expires_at"]) >= now()
                and row["redirect_uri"] == redirect_uri
                and _VERIFIER.fullmatch(verifier) is not None
                and hmac.compare_digest(challenge, str(row["challenge"]))
            )
            if valid:
                return self._store_grant(conn, grant_id, client_id, int(row["user_id"]))
        # Raised after the transaction, so a used code stays used.
        raise bad

    def refresh(self, token: str, client_id: str) -> dict[str, Any]:
        h = _hash(token)
        with self._db.transaction() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_oauth_grants WHERE refresh_hash = ? OR used_refresh = ?",
                (h, h),
            ).fetchone()
            row = dict(r) if r else None
            if row is not None and row["client_id"] == client_id:
                if row["refresh_hash"] == h and int(row["refresh_expires_at"]) >= now():
                    return self._store_grant(
                        conn, row["id"], client_id, int(row["user_id"]), used=h
                    )
                # An old refresh token came back: someone else may hold it.
                conn.execute("DELETE FROM mindpool_oauth_grants WHERE id = ?", (row["id"],))
        raise OAuthError("invalid_grant", "登录已过期，请重新连接")

    def _store_grant(
        self, conn: Any, grant_id: str, client_id: str, user_id: int, used: str = ""
    ) -> dict[str, Any]:
        access, refresh = f"mpo_{secrets.token_urlsafe(32)}", f"mpo_r_{secrets.token_urlsafe(32)}"
        t = now()
        fresh = (_hash(access), t + ACCESS_TTL, _hash(refresh), used, t + REFRESH_TTL)
        if used:
            cur = conn.execute(
                "UPDATE mindpool_oauth_grants SET access_hash = ?, access_expires_at = ?, "
                "refresh_hash = ?, used_refresh = ?, refresh_expires_at = ? "
                "WHERE id = ? AND refresh_hash = ?",
                (*fresh, grant_id, used),
            )
            if not getattr(cur, "rowcount", 0):
                raise OAuthError("invalid_grant", "登录已过期，请重新连接")
        else:
            conn.execute(
                "INSERT INTO mindpool_oauth_grants(access_hash, access_expires_at, refresh_hash, "
                "used_refresh, refresh_expires_at, id, client_id, user_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*fresh, grant_id, client_id, user_id, t),
            )
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": ACCESS_TTL,
            "refresh_token": refresh,
            "scope": SCOPE,
            "user_id": user_id,
        }

    def user_for_token(self, token: str) -> int | None:
        if not token.startswith("mpo_"):
            return None
        with self._db.transaction() as conn:
            r = conn.execute(
                "SELECT id, user_id, last_used_at FROM mindpool_oauth_grants "
                "WHERE access_hash = ? AND access_expires_at >= ?",
                (_hash(token), now()),
            ).fetchone()
            if r is None:
                return None
            row = dict(r)
            if now() - int(row["last_used_at"]) >= 60:
                conn.execute(
                    "UPDATE mindpool_oauth_grants SET last_used_at = ? WHERE id = ?",
                    (now(), row["id"]),
                )
        return int(row["user_id"])

    def revoke_token(self, token: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_oauth_grants WHERE access_hash = ? OR refresh_hash = ?",
                (_hash(token), _hash(token)),
            )

    # ── a person's connected apps ─────────────────────────────────────────

    def apps(self, user_id: int) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT g.id, c.name, g.created_at, g.last_used_at FROM mindpool_oauth_grants g "
                "JOIN mindpool_oauth_clients c ON c.client_id = g.client_id "
                "WHERE g.user_id = ? AND g.refresh_expires_at >= ? ORDER BY g.created_at DESC",
                (user_id, now()),
            ).fetchall()
        return [dict(r) for r in rows]

    def revoke_app(self, user_id: int, grant_id: str) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM mindpool_oauth_grants WHERE id = ? AND user_id = ?",
                (grant_id, user_id),
            )
            return bool(getattr(cur, "rowcount", 0))


def redirect_with(uri: str, params: dict[str, str]) -> str:
    sep = "&" if urlsplit(uri).query else "?"
    return f"{uri}{sep}{urlencode({k: v for k, v in params.items() if v})}"
