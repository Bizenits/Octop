"""Quota alerts at 80% and 100%: kept for the admin page, sent to chat robots."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import os
import time
from typing import Any, Literal
from urllib.parse import quote_plus, urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator

from octop.infra.utils.ulid import new_ulid

from .store import now

logger = logging.getLogger(__name__)

THRESHOLDS = (80, 100)
SCHEMA = (
    # The id names the subject, period, quota and threshold, so one alert is
    # raised once even when several server processes meter at the same time.
    """CREATE TABLE IF NOT EXISTS mindpool_alerts (
        id        TEXT PRIMARY KEY,
        ts        BIGINT NOT NULL,
        scope     TEXT NOT NULL,
        subject   TEXT NOT NULL,
        label     TEXT NOT NULL,
        period    TEXT NOT NULL,
        threshold BIGINT NOT NULL,
        used      BIGINT NOT NULL,
        quota     BIGINT NOT NULL,
        delivery  TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_alerts_ts ON mindpool_alerts(ts)",
)

ROBOT_HOSTS = {
    "feishu": ("open.feishu.cn", "open.larksuite.com"),
    "wecom": ("qyapi.weixin.qq.com",),
    "dingtalk": ("oapi.dingtalk.com",),
}


def _extra_hosts() -> set[str]:
    """Hosts of privately deployed chat servers, from MINDPOOL_ALERT_HOSTS."""
    raw = os.environ.get("MINDPOOL_ALERT_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


class Robot(BaseModel):
    id: str = Field(default="", max_length=40)
    kind: Literal["feishu", "wecom", "dingtalk"]
    name: str = Field(default="", max_length=60)
    url: str = Field(
        default="", max_length=600, description="Webhook address; blank keeps the saved one."
    )
    secret: str = Field(
        default="", max_length=200, description="Signing secret; blank keeps the saved one."
    )

    @field_validator("url")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


def check_robot_url(robot: Robot) -> None:
    parts = urlsplit(robot.url)
    host = (parts.hostname or "").lower()
    if host in _extra_hosts() and parts.scheme in ("http", "https"):
        return
    if parts.scheme != "https" or host not in ROBOT_HOSTS[robot.kind]:
        allowed = "、".join(ROBOT_HOSTS[robot.kind])
        raise ValueError(f"机器人地址要以 https:// 开头，域名是 {allowed}")


class AlertSettings(BaseModel):
    robots: list[Robot] = Field(default_factory=list, max_length=10)
    send_personal: bool = Field(
        default=False, description="Also send a person's daily quota alerts to the robots."
    )
    failure_percent: int = Field(
        default=20,
        ge=0,
        le=100,
        description="Alert when this share of the last hour's model calls failed; 0 = off.",
    )
    failure_min_calls: int = Field(
        default=20,
        ge=1,
        le=100000,
        description="…counting only hours with at least this many calls.",
    )


def signed_request(robot: Robot, text: str, t: float) -> tuple[str, dict[str, Any]]:
    """Webhook address and body for one text message, signed the way each product asks."""
    if robot.kind == "feishu":
        body: dict[str, Any] = {"msg_type": "text", "content": {"text": text}}
        if robot.secret:
            stamp = str(int(t))
            key = f"{stamp}\n{robot.secret}".encode()
            body["timestamp"] = stamp
            body["sign"] = base64.b64encode(hmac.new(key, b"", hashlib.sha256).digest()).decode()
        return robot.url, body
    body = {"msgtype": "text", "text": {"content": text}}
    if robot.kind == "dingtalk" and robot.secret:
        stamp = str(int(t * 1000))
        digest = hmac.new(
            robot.secret.encode(), f"{stamp}\n{robot.secret}".encode(), hashlib.sha256
        ).digest()
        sign = quote_plus(base64.b64encode(digest))
        sep = "&" if "?" in robot.url else "?"
        return f"{robot.url}{sep}timestamp={stamp}&sign={sign}", body
    return robot.url, body


async def send_robot(http: httpx.AsyncClient, robot: Robot, text: str) -> str:
    """Send one message; returns an error text, or "" when the robot took it."""
    url, body = signed_request(robot, text, time.time())
    try:
        resp = await http.post(url, json=body, timeout=15.0)
        data = resp.json() if resp.content else {}
    except (httpx.HTTPError, ValueError) as exc:
        return f"发送失败：{type(exc).__name__}"
    if resp.status_code >= 400:
        return f"HTTP {resp.status_code}"
    code = data.get("errcode", data.get("code", data.get("StatusCode", 0)))
    if code not in (0, "0", None):
        return str(data.get("errmsg") or data.get("msg") or code)[:200]
    return ""


def crossed(used: int, quota: int) -> list[int]:
    """Thresholds reached, highest only: jumping past both sends one message."""
    if quota <= 0:
        return []
    hit = [p for p in THRESHOLDS if used * 100 >= quota * p]
    return hit[-1:]


class Alerts:
    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._db = rt.server.services.db
        self._tasks: set[asyncio.Task[None]] = set()

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    # settings
    def settings(self) -> AlertSettings:
        body, _ = self.rt.store.get_policy("alerts")
        return AlertSettings.model_validate(body) if body else AlertSettings()

    def public_settings(self) -> dict[str, Any]:
        s = self.settings()
        return {
            "send_personal": s.send_personal,
            "failure_percent": s.failure_percent,
            "failure_min_calls": s.failure_min_calls,
            "robots": [
                {
                    "id": r.id,
                    "kind": r.kind,
                    "name": r.name,
                    "url_hint": f"{r.url[:36]}…{r.url[-4:]}" if len(r.url) > 44 else r.url[:36],
                    "has_secret": bool(r.secret),
                }
                for r in s.robots
            ],
        }

    def save_settings(self, s: AlertSettings, user_id: int) -> None:
        saved = {r.id: r for r in self.settings().robots}
        for r in s.robots:
            old = saved.get(r.id)
            if old is not None and old.kind == r.kind:
                if not r.url:
                    r.url = old.url
                    r.secret = r.secret or old.secret
            else:
                r.id = str(new_ulid())
            check_robot_url(r)
        self.rt.store.put_policy(s.model_dump(), user_id, name="alerts")

    # raising
    def raise_if_crossed(
        self, *, scope: str, subject: str, label: str, period: str, used: int, quota: int
    ) -> None:
        for threshold in crossed(used, quota):
            aid = f"{scope}:{subject}:{period}:{quota}:{threshold}"
            with self._db.transaction() as conn:
                cur = conn.execute(
                    "INSERT INTO mindpool_alerts(id, ts, scope, subject, label, period, "
                    "threshold, used, quota) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (id) DO NOTHING",
                    (aid, now(), scope, subject, label, period, threshold, used, quota),
                )
                new = int(getattr(cur, "rowcount", 0) or 0) > 0
            if not new:
                continue
            settings = self.settings()
            if scope == "user" and not settings.send_personal:
                continue
            if settings.robots:
                task = asyncio.create_task(
                    self._send(aid, settings.robots, message(scope, label, threshold, used, quota))
                )
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

    def notify(self, aid: str, text: str, scope: str = "system") -> bool:
        """A one-off notice to the group robots (sync failures, health problems)."""
        with self._db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO mindpool_alerts(id, ts, scope, subject, label, period, "
                "threshold, used, quota) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0) "
                "ON CONFLICT (id) DO NOTHING",
                (aid, now(), scope, aid, text[:200], ""),
            )
            new = int(getattr(cur, "rowcount", 0) or 0) > 0
        robots = self.settings().robots
        if new and robots:
            task = asyncio.create_task(self._send(aid, robots, text))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return new

    async def broadcast(self, text: str) -> list[str]:
        """Send a message to every robot now; returns the errors."""
        errors = []
        for r in self.settings().robots:
            error = await send_robot(self.rt.http(), r, text)
            if error:
                errors.append(f"{r.name or r.kind}：{error}")
        return errors

    async def _send(self, aid: str, robots: list[Robot], text: str) -> None:
        results = []
        for r in robots:
            error = await send_robot(self.rt.http(), r, text)
            if error:
                logger.warning("mindpool alert: robot %s failed: %s", r.name or r.kind, error)
            results.append(f"{r.name or r.kind}：{error or '已发送'}")
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE mindpool_alerts SET delivery = ? WHERE id = ?",
                ("；".join(results)[:500], aid),
            )

    async def stop(self) -> None:
        for task in list(self._tasks):
            task.cancel()

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mindpool_alerts ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]


def message(scope: str, label: str, threshold: int, used: int, quota: int) -> str:
    who = {"company": "全公司本月", "department": f"部门“{label}”本月"}.get(scope, f"{label} 今天")
    state = (
        "的 AI 额度已用完，新的调用会被拒绝"
        if threshold >= 100
        else f"的 AI 额度已用到 {used * 100 // quota}%"
    )
    return f"【Mindpool】{who}{state}（{used:,} / {quota:,} Token）"
