"""What an upgrade must keep: counts and a few samples read through the server's API.

python snapshot.py <server url> <admin token> <work url> <work token> > snap.json
"""

from __future__ import annotations

import json
import sys
import urllib.request


def get(url: str, token: str) -> object:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except Exception as exc:  # noqa: BLE001 - recorded as the value
        return {"error": str(exc)}


def main() -> None:
    s, at, w, wt = sys.argv[1:5]
    a = f"{s}/api/mindpool/admin"
    records = get(f"{a}/records?limit=500", at)
    first = records[0] if isinstance(records, list) and records else {}
    opened = get(f"{a}/records/{first.get('id')}", at) if first else {}
    usage = get(f"{a}/usage?days=30", at)
    rows = usage.get("rows", []) if isinstance(usage, dict) else []
    depts = get(f"{a}/departments", at)
    policy = get(f"{a}/policy", at)
    devices = get(f"{a}/devices", at)
    knowledge = get(f"{a}/knowledge", at)
    status = get(f"{w}/api/mindpool/client/status", wt)
    import hashlib

    answers = {}
    for r in records if isinstance(records, list) else []:
        one = get(f"{a}/records/{r.get('id')}", at)
        body = json.dumps(
            {k: one.get(k) for k in ("question", "answer", "files", "tools")}
            if isinstance(one, dict)
            else one,
            ensure_ascii=False,
            sort_keys=True,
        )
        answers[r.get("id")] = hashlib.sha256(body.encode()).hexdigest()[:16]
    out = {
        "record_bodies": answers,
        "version": get(f"{s}/api/mindpool/info", at),
        "records": len(records) if isinstance(records, list) else records,
        "first_record": {k: first.get(k) for k in ("id", "title", "user_label", "level")},
        "first_answer": (opened or {}).get("answer") if isinstance(opened, dict) else None,
        "usage_rows": len(rows),
        "usage_tokens": sum(int(r.get("tokens") or r.get("total_tokens") or 0) for r in rows),
        "departments": sorted(
            (d["name"], d["config"]["work"].get("daily_token_quota"))
            for d in (depts.get("departments", []) if isinstance(depts, dict) else [])
        ),
        "policy_version": policy.get("version") if isinstance(policy, dict) else policy,
        "policy_models": [m.get("id") for m in policy.get("policy", {}).get("models", [])]
        if isinstance(policy, dict)
        else None,
        "devices": sorted(
            (d.get("user_label") or str(d.get("user_id")), d.get("mode"), d.get("status"))
            for d in (devices if isinstance(devices, list) else [])
        ),
        "knowledge": len(knowledge)
        if isinstance(knowledge, list)
        else len(knowledge.get("items", []))
        if isinstance(knowledge, dict)
        else knowledge,
        "client": {
            "status": status.get("status") if isinstance(status, dict) else status,
            "user": (status.get("user") or {}).get("label") if isinstance(status, dict) else None,
            "notice_pending": ((status.get("notice") or {}).get("pending"))
            if isinstance(status, dict)
            else None,
        },
    }
    print(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
