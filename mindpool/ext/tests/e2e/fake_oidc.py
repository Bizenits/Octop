"""Minimal OpenID Connect identity provider for end-to-end tests.

Signs everyone in as the user named by ``login_hint`` on the authorize URL
(default ``bob``) without a login form, so tests can walk the whole browser
round trip with plain HTTP. Never use outside tests.

    python fake_oidc.py 19200
"""

from __future__ import annotations

import base64
import json
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 19200
ISSUER = f"http://127.0.0.1:{PORT}"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = "test-key"
CODES: dict[str, dict[str, str]] = {}
DEFAULT_USER = "bob"


def _b64(n: int) -> str:
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def jwks() -> dict[str, object]:
    pub = KEY.public_key().public_numbers()
    return {
        "keys": [
            {
                "kty": "RSA",
                "kid": KID,
                "use": "sig",
                "alg": "RS256",
                "n": _b64(pub.n),
                "e": _b64(pub.e),
            }
        ]
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args: object) -> None:  # quiet
        pass

    def _json(self, body: object, status: int = 200) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/.well-known/openid-configuration":
            self._json(
                {
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token",
                    "jwks_uri": f"{ISSUER}/jwks",
                    "userinfo_endpoint": f"{ISSUER}/userinfo",
                    "response_types_supported": ["code"],
                    "subject_types_supported": ["public"],
                    "id_token_signing_alg_values_supported": ["RS256"],
                }
            )
        elif url.path == "/jwks":
            self._json(jwks())
        elif url.path == "/authorize":
            user = q.get("login_hint", DEFAULT_USER)
            code = secrets.token_urlsafe(16)
            CODES[code] = {"user": user, "nonce": q.get("nonce", ""), "client_id": q["client_id"]}
            target = q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]})
            self.send_response(302)
            self.send_header("location", target)
            self.end_headers()
        else:
            self._json({"error": "not_found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("content-length", "0"))
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode()).items()}
        if urlsplit(self.path).path != "/token":
            self._json({"error": "not_found"}, 404)
            return
        entry = CODES.pop(form.get("code", ""), None)
        if entry is None:
            self._json({"error": "invalid_grant"}, 400)
            return
        now = int(time.time())
        user = entry["user"]
        claims = {
            "iss": ISSUER,
            "sub": f"sub-{user}",
            "aud": entry["client_id"],
            "iat": now,
            "exp": now + 600,
            "nonce": entry["nonce"],
            "email": f"{user}@example.com",
            "email_verified": True,
            "name": user.capitalize(),
            "preferred_username": user,
        }
        token = jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": KID})
        self._json({"access_token": "at-" + user, "token_type": "Bearer", "id_token": token})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
