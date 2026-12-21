"""End-to-end: a work instance enrolls through company sign-in (OIDC).

Plays the part of the employee's browser with plain HTTP, against up.sh:

1. the work instance starts a sign-in enrollment and gives a server page URL;
2. on the server, the browser signs in with the company identity provider;
3. the signed-in employee approves this computer;
4. the server sends the browser back to the work instance's loopback address,
   which finishes the enrollment.

    python sso_flow.py http://127.0.0.1:18089 http://127.0.0.1:18090 <work-jwt>
"""

from __future__ import annotations

import sys
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

W, S, WT = sys.argv[1], sys.argv[2], sys.argv[3]
work = httpx.Client(headers={"authorization": f"Bearer {WT}"}, timeout=30, trust_env=False)
browser = httpx.Client(timeout=30, trust_env=False)  # keeps the SSO state cookie


def check(label: str, ok: bool, detail: object = "") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {label} {detail}")
    if not ok:
        sys.exit(1)


view = work.post(f"{W}/api/mindpool/client/enroll", json={"sso": True}).json()
pending = view["pending"]
check("1 sign-in enrollment started", bool(pending and pending["sso"]), pending["verification_url"])
url = urlsplit(pending["verification_url"])
code = parse_qs(url.query)["code"][0]
redirect_after = f"{url.path}?{url.query}"

providers = browser.get(f"{S}/api/auth/oauth/status").json()["providers"]
check(
    "2 server offers company sign-in",
    any(p.get("enabled") for p in providers),
    [p["kind"] for p in providers],
)
started = browser.post(
    f"{S}/api/auth/oauth/start", json={"kind": "oidc", "redirect_after": redirect_after}
).json()
idp = browser.get(started["authorization_url"] + "&" + urlencode({"login_hint": "carol"}))
back = browser.get(idp.headers["location"])
complete = urlsplit(back.headers["location"])
frag = parse_qs(complete.fragment)
check(
    "3 identity provider round trip", complete.path == "/login/oidc/complete", frag.get("redirect")
)
login = browser.post(f"{S}/api/auth/oidc/exchange", json={"code": frag["code"][0]}).json()
token = login["access_token"]
check("4 signed in on the server as", bool(token), login["user"].get("username"))
auth = {"authorization": f"Bearer {token}"}

look = browser.get(f"{S}/api/mindpool/enroll/lookup", params={"code": code}, headers=auth).json()
check(
    "5 approval page sees this computer",
    look["status"] == "pending" and look["sso"],
    look["device"]["name"],
)
decided = browser.post(
    f"{S}/api/mindpool/enroll/decide", json={"user_code": code, "approve": True}, headers=auth
).json()
check(
    "6 approve returns a loopback redirect",
    decided.get("redirect", "").startswith(W),
    decided.get("redirect", "")[:60],
)

# A forged confirm does not finish anything.
bad = browser.get(f"{W}/api/mindpool/client/sso/callback", params={"code": code, "confirm": "nope"})
check("7 wrong confirm refused", bad.status_code == 400)
status = work.get(f"{W}/api/mindpool/client/status").json()
check("  still pending", status["status"] == "pending")

done = browser.get(decided["redirect"])
check(
    "8 browser lands back on this computer",
    done.status_code == 200 and "已登录公司账号" in done.text,
)
status = work.get(f"{W}/api/mindpool/client/status").json()
check("9 enrolled as", status["status"] == "enrolled", status["user"].get("label"))
again = browser.get(decided["redirect"])
check("10 redirect cannot be replayed", again.status_code == 400)
