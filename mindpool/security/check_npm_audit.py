"""Fail when npm audit reports a moderate-or-worse package that is not in the allowlist."""

from __future__ import annotations

import json
import sys

RANK = {"info": 0, "low": 1, "moderate": 2, "high": 3, "critical": 4}


def main(report: str, allowlist: str) -> int:
    with open(report, encoding="utf-8") as fh:
        data = json.load(fh)
    allowed = set()
    with open(allowlist, encoding="utf-8") as fh:
        for line in fh:
            parts = line.split()
            if len(parts) >= 2 and parts[0] == "npm":
                allowed.add(parts[1])
    bad = []
    for name, v in (data.get("vulnerabilities") or {}).items():
        if RANK.get(v.get("severity", "low"), 1) >= RANK["moderate"] and name not in allowed:
            bad.append(f"{name} ({v.get('severity')})")
    for name in sorted(bad):
        print(f"not allowed: {name}")
    print(f"{len(data.get('vulnerabilities') or {})} packages with advisories, {len(bad)} not allowed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
