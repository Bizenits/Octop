"""Model channels (batch 16): fallbacks and a breaker per upstream provider.

A route may list up to three fallbacks (another provider, or another model at
the same one). The gateway tries the route's own channel first, then the
fallbacks in order, when a channel cannot be reached or answers 408, 429 or 5xx.
A provider that failed three times in a row is tried last for a minute, so one
dead channel does not add its timeout to every call. The breaker lives in each
server process; every attempt is metered, a failed one as ``failover_<cause>``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

RETRYABLE = frozenset({408, 429, 500, 502, 503, 504})
TRIP_AFTER = 3
OPEN_SECONDS = 60.0


@dataclass
class _State:
    failures: int = 0
    open_until: float = 0.0
    last_error: str = ""
    tripped: int = 0


@dataclass
class Breaker:
    states: dict[str, _State] = field(default_factory=dict)

    def available(self, provider: str, at: float | None = None) -> bool:
        s = self.states.get(provider)
        return s is None or s.open_until <= (time.monotonic() if at is None else at)

    def ok(self, provider: str) -> None:
        s = self.states.get(provider)
        if s is not None:
            s.failures = 0
            s.open_until = 0.0

    def fail(self, provider: str, error: str, at: float | None = None) -> None:
        s = self.states.setdefault(provider, _State())
        s.failures += 1
        s.last_error = error[:200]
        if s.failures >= TRIP_AFTER:
            s.open_until = (time.monotonic() if at is None else at) + OPEN_SECONDS
            s.tripped += 1
            s.failures = 0

    def view(self) -> list[dict[str, Any]]:
        t = time.monotonic()
        return [
            {
                "provider": p,
                "open": s.open_until > t,
                "seconds_left": max(0, int(s.open_until - t)),
                "failures": s.failures,
                "tripped": s.tripped,
                "last_error": s.last_error,
            }
            for p, s in sorted(self.states.items())
        ]


def channels(route: dict[str, Any], breaker: Breaker) -> list[dict[str, Any]]:
    """The route's own channel and its fallbacks, healthy ones first, each as a route."""
    own = [{**route, "fallback": False}]
    extra = [
        {**route, "provider": f["provider"], "model": f["model"], "fallback": True}
        for f in route.get("fallbacks") or []
    ]
    seen: set[tuple[str, str]] = set()
    out = []
    for c in own + extra:
        key = (c["provider"], c["model"])
        if key not in seen:
            seen.add(key)
            out.append(c)
    healthy = [c for c in out if breaker.available(c["provider"])]
    tripped = [c for c in out if not breaker.available(c["provider"])]
    return healthy + tripped


def cause(status: int | None, exc: Exception | None = None) -> str:
    if exc is not None:
        return "timeout" if "Timeout" in type(exc).__name__ else "error"
    return f"http_{status}"
