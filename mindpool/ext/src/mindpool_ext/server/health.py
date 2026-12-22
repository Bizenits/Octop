"""System health and client versions, for the admin's one-page check.

Everything here is read from tables that already exist; nothing is stored.
Each check says ok, warn or error with one plain sentence, so the page can
show what needs attention first.
"""

from __future__ import annotations

import shutil
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from ..version import product_version
from .policy import version_tuple
from .store import now

Level = Literal["ok", "warn", "error"]
SEEN_DAYS = 30


def _check(key: str, level: Level, text: str, **extra: Any) -> dict[str, Any]:
    return {"key": key, "level": level, "text": text, **extra}


def client_versions(rt: Any) -> dict[str, Any]:
    """Active computers seen in the last 30 days, by version and mode."""
    since = now() - SEEN_DAYS * 86400
    devices = [d for d in rt.store.list_devices() if d.status == "active"]
    seen = [d for d in devices if d.last_seen_at >= since]
    by_version: Counter[tuple[str, str]] = Counter(
        (d.client_version or "未知", d.mode) for d in seen
    )
    published = [r for r in rt.releases.all() if r["published"]]
    latest = published[0]["version"] if published else ""
    rows: list[dict[str, Any]] = []
    for (version, mode), count in sorted(
        by_version.items(), key=lambda kv: (version_tuple(kv[0][0]), kv[0][1]), reverse=True
    ):
        policy, _ = rt.policy(mode)
        rows.append(
            {
                "version": version,
                "mode": mode,
                "count": count,
                "latest": bool(latest) and version == latest,
                "below_min": version != "未知"
                and version_tuple(version) < version_tuple(policy.min_client_version),
            }
        )
    older = sum(
        r["count"]
        for r in rows
        if latest and r["version"] != "未知" and version_tuple(r["version"]) < version_tuple(latest)
    )
    return {
        "latest": latest,
        "server_version": product_version(),
        "active": len(devices),
        "seen": len(seen),
        "not_seen": len(devices) - len(seen),
        "older_than_latest": older,
        "rows": rows,
    }


def _gateway(rt: Any) -> dict[str, Any]:
    since = now() - 3600
    with rt.server.services.db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT status, latency_ms FROM mindpool_gateway_usage WHERE ts >= ?", (since,)
            ).fetchall()
        ]
    # An attempt that failed over to another channel is not a failed call.
    failovers = sum(1 for r in rows if str(r["status"]).startswith("failover_"))
    rows = [r for r in rows if not str(r["status"]).startswith("failover_")]
    calls = len(rows)
    failed = sum(1 for r in rows if r["status"] != "ok")
    lat = sorted(int(r["latency_ms"]) for r in rows if r["status"] == "ok")

    def pct(p: float) -> int:
        return lat[min(len(lat) - 1, int(len(lat) * p))] if lat else 0

    return {
        "calls": calls,
        "failed": failed,
        "failure_rate": round(failed / calls, 4) if calls else 0.0,
        "p50_ms": pct(0.5),
        "p95_ms": pct(0.95),
        "failovers": failovers,
        "channels_open": [c["provider"] for c in rt.breaker.view() if c["open"]],
    }


def _database(rt: Any) -> dict[str, Any]:
    db = rt.server.services.db
    dialect = str(getattr(db, "dialect", "sqlite"))
    out: dict[str, Any] = {"dialect": dialect}
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1").fetchone()
        out["ok"] = True
    except Exception as exc:
        out["ok"] = False
        out["error"] = str(exc)[:200]
    path = getattr(db, "path", None)
    if isinstance(path, Path) and path.exists():
        out["size_mb"] = round(
            sum(p.stat().st_size for p in path.parent.glob(path.name + "*")) / 1e6, 1
        )
        usage = shutil.disk_usage(path.parent)
        out["disk_free_gb"] = round(usage.free / 1e9, 1)
        out["disk_free_percent"] = round(usage.free * 100 / usage.total, 1) if usage.total else 0
    return out


def health(rt: Any) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    db = _database(rt)
    if not db["ok"]:
        checks.append(_check("database", "error", f"数据库连不上：{db.get('error', '')}"))
    else:
        free = db.get("disk_free_percent")
        if free is not None and free < 10:
            checks.append(_check("disk", "error", f"数据目录所在磁盘只剩 {free}% 空间"))
        elif free is not None and free < 20:
            checks.append(_check("disk", "warn", f"数据目录所在磁盘只剩 {free}% 空间"))
        else:
            checks.append(_check("database", "ok", "数据库正常"))
    alive = [i for i in rt.cluster.instances() if i["alive"]]
    if len(alive) > 1 and db.get("dialect") == "sqlite":
        checks.append(
            _check(
                "cluster",
                "error",
                f"有 {len(alive)} 台服务端实例在用同一个 SQLite 文件，请改用 PostgreSQL",
            )
        )
    elif len(alive) > 1:
        checks.append(_check("cluster", "ok", f"{len(alive)} 台服务端实例在运行"))
    models = [p for p in rt.provider_rows() if getattr(p, "enabled", True)]
    checks.append(
        _check("models", "ok", f"已配置 {len(models)} 个模型服务")
        if models
        else _check("models", "error", "没有可用的模型服务，员工的调用都会失败")
    )
    gw = _gateway(rt)
    if gw["channels_open"]:
        checks.append(
            _check(
                "channels",
                "warn",
                f"模型通道暂停使用（连续失败）：{'、'.join(gw['channels_open'])}，正在用备用通道",
            )
        )
    if gw["calls"] >= 20 and gw["failure_rate"] >= 0.2:
        checks.append(
            _check(
                "gateway",
                "error",
                f"最近一小时模型调用失败 {gw['failed']} 次，占 {gw['failure_rate']:.0%}",
            )
        )
    elif gw["calls"] >= 20 and gw["failure_rate"] >= 0.05:
        checks.append(
            _check(
                "gateway",
                "warn",
                f"最近一小时模型调用失败 {gw['failed']} 次，占 {gw['failure_rate']:.0%}",
            )
        )
    else:
        checks.append(_check("gateway", "ok", f"最近一小时 {gw['calls']} 次模型调用"))
    dlp = rt.dlp.public_settings()
    if not dlp["ready"]:
        checks.append(_check("dlp", "error", "敏感内容规则没有就绪，所有模型调用都会被拒绝"))
    elif dlp["example"]:
        checks.append(_check("dlp", "warn", "敏感内容检查还在用通用示例规则"))
    else:
        checks.append(_check("dlp", "ok", "敏感内容规则已就绪"))
    analysis = rt.analyzer.store.runs(limit=1)
    if analysis and analysis[0]["status"] == "failed":
        checks.append(
            _check("analysis", "warn", f"上次分析失败：{str(analysis[0]['error'])[:120]}")
        )
    sync = rt.orgsync.last_real_run()
    settings = rt.orgsync.settings()
    if settings.enabled:
        if sync is None:
            checks.append(_check("orgsync", "warn", "组织同步已开启，还没有成功跑过"))
        elif sync["status"] == "failed":
            checks.append(
                _check("orgsync", "error", f"上次组织同步失败：{str(sync['error'])[:120]}")
            )
        elif sync["status"] == "held":
            checks.append(_check("orgsync", "warn", "上次组织同步发现离职人数异常，没有处理离职"))
        elif now() - int(sync["started_at"]) > settings.interval_hours * 3600 * 2 + 1200:
            checks.append(_check("orgsync", "warn", "组织同步已经很久没跑了"))
        else:
            checks.append(_check("orgsync", "ok", "组织同步正常"))
    pending = sum(1 for x in rt.orgsync.leavers() if x["status"] == "pending")
    if pending:
        checks.append(_check("leavers", "warn", f"有 {pending} 位离职人员等待办理"))
    versions = client_versions(rt)
    below = sum(r["count"] for r in versions["rows"] if r["below_min"])
    if below:
        checks.append(
            _check("clients", "warn", f"{below} 台电脑的客户端低于最低版本，会被要求升级")
        )
    order = {"error": 0, "warn": 1, "ok": 2}
    checks.sort(key=lambda c: order[c["level"]])
    worst: Level = checks[0]["level"] if checks else "ok"
    return {
        "level": worst,
        "checks": checks,
        "database": db,
        "gateway": gw,
        "versions": versions,
        "instances": len(alive),
        "storage": rt.storage.settings().kind,
        "checked_at": now(),
    }


def gateway_alert(rt: Any, hour: str) -> tuple[str, str] | None:
    """The alert to raise for the last hour's failure rate, once per clock hour; None if fine.

    Runs in a worker thread; the caller sends it from the event loop.
    """
    settings = rt.alerts.settings()
    if not settings.failure_percent:
        return None
    gw = _gateway(rt)
    if gw["calls"] < settings.failure_min_calls:
        return None
    if gw["failure_rate"] * 100 < settings.failure_percent:
        return None
    text = (
        f"【Mindpool】最近一小时模型调用失败 {gw['failed']} / {gw['calls']} 次"
        f"（{gw['failure_rate']:.0%}），超过告警线 {settings.failure_percent}%。"
    )
    if gw["channels_open"]:
        text += f"暂停中的通道：{'、'.join(gw['channels_open'])}。"
    text += "请在“系统健康”里查看，并检查模型服务和密钥。"
    return f"gateway-failures:{hour}", text
