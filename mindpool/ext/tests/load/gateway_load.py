"""Load test of the company gateway: concurrent chat calls, latency and throughput.

    python gateway_load.py <server url> <device token> [--calls 2000] [--concurrency 50]
                           [--seed-usage 0] [--db <server database path>]

Registers one work session with the device token, then sends non-streaming chat
calls through the gateway to whatever model the policy routes ("fake-chat" in
the end-to-end setup, whose fake upstream answers at once). With --seed-usage N
it first writes N old usage rows straight into a SQLite server database, to see
how the quota checks behave on a busy month. Prints one summary line as JSON.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import statistics
import time
import uuid

import httpx


def seed(db: str, rows: int, user_id: int, device_id: str) -> None:
    conn = sqlite3.connect(db)
    t = int(time.time())
    batch = []
    for i in range(rows):
        batch.append(
            (uuid.uuid4().hex, t - (i % (25 * 86400)), user_id + (i % 500), device_id,
             "fake-chat", "upstream", "fake-chat", 10, 10, 20, 5, "ok", "s", "", f"g{i % 20}")
        )  # fmt: skip
        if len(batch) >= 20000:
            conn.executemany(
                "INSERT INTO mindpool_gateway_usage VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch
            )
            batch = []
    if batch:
        conn.executemany(
            "INSERT INTO mindpool_gateway_usage VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch
        )
    # The daily totals that 1.10.0 keeps as calls are metered (UTC days, as in the test setup).
    has_daily = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'mindpool_usage_daily'"
    ).fetchone()
    if has_daily:
        conn.execute(
            "INSERT INTO mindpool_usage_daily(day, user_id, mode, department_id, calls, tokens) "
            "SELECT date(ts, 'unixepoch'), user_id, 'work', department_id, COUNT(*), SUM(total_tokens) "
            "FROM mindpool_gateway_usage WHERE device_id = ? "
            "GROUP BY date(ts, 'unixepoch'), user_id, department_id",
            (device_id,),
        )
    conn.commit()
    conn.close()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("server")
    ap.add_argument("token")
    ap.add_argument("--calls", type=int, default=2000)
    ap.add_argument("--concurrency", type=int, default=50)
    ap.add_argument("--model", default="fake-chat")
    ap.add_argument("--seed-usage", type=int, default=0)
    ap.add_argument("--db", default="")
    args = ap.parse_args()
    head = {"Authorization": f"Bearer {args.token}"}
    async with httpx.AsyncClient(timeout=60.0) as http:
        r = await http.post(
            f"{args.server}/api/mindpool/device/sessions",
            json={"session_id": "load-" + uuid.uuid4().hex, "project_alias": "LOAD"},
            headers=head,
        )
        r.raise_for_status()
        ticket = r.json()["ticket"]
        if args.seed_usage and args.db:
            seed(args.db, args.seed_usage, 100000, "seed-device")
        head["X-Mindpool-Ticket"] = ticket
        body = {"model": args.model, "messages": [{"role": "user", "content": "压测"}]}
        latencies: list[float] = []
        errors: dict[str, int] = {}
        queue: asyncio.Queue[int] = asyncio.Queue()
        for i in range(args.calls):
            queue.put_nowait(i)

        async def worker() -> None:
            while not queue.empty():
                queue.get_nowait()
                t0 = time.perf_counter()
                try:
                    resp = await http.post(
                        f"{args.server}/api/mindpool/gw/v1/chat/completions",
                        json=body,
                        headers=head,
                    )
                    key = "ok" if resp.status_code == 200 else f"http_{resp.status_code}"
                except httpx.HTTPError as exc:
                    key = type(exc).__name__
                latencies.append(time.perf_counter() - t0)
                errors[key] = errors.get(key, 0) + 1

        start = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(args.concurrency)))
        took = time.perf_counter() - start
    latencies.sort()
    q = statistics.quantiles(latencies, n=100)
    print(
        json.dumps(
            {
                "calls": args.calls,
                "concurrency": args.concurrency,
                "seeded_usage_rows": args.seed_usage,
                "seconds": round(took, 2),
                "calls_per_second": round(args.calls / took, 1),
                "p50_ms": round(q[49] * 1000, 1),
                "p95_ms": round(q[94] * 1000, 1),
                "p99_ms": round(q[98] * 1000, 1),
                "results": errors,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
