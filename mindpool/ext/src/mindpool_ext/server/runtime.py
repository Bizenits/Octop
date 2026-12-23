"""Per-process state of the server role, reachable from any route."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import Request

from .access import Access
from .admin_log import AdminLog
from .alerts import Alerts
from .audit import Audit
from .channels import Breaker
from .cluster import Cluster
from .collab import Collab
from .company_knowledge import CompanyKnowledge
from .departments import CompanyQuota, Department, Departments, explain_policy
from .dlp import Dlp
from .docsources import DocSources
from .knowledge_log import KnowledgeLog
from .oauth import OAuthStore
from .ops import Ops
from .orgsync import OrgSync
from .policy import PersonalPolicy, WorkPolicy, with_check_notice
from .privacy import PrivacyStore
from .spotcheck import SpotChecks
from .storage import Storage
from .store import MindpoolStore
from .twins import Twins


class ServerRuntime:
    def __init__(self, server: Any) -> None:
        self.server = server
        self.store = MindpoolStore(server.services.db)
        self.cluster = Cluster(server.services.db)
        self.store.day_of = self.day_of
        self.departments = Departments(server)
        from .minutes import Minutes

        self.minutes = Minutes(self)
        from .live import Live

        self.live = Live(self)
        self.alerts = Alerts(self)
        self.admin_log = AdminLog(self)
        self.knowledge_log = KnowledgeLog(self)
        self.access = Access(self)
        self.audit = Audit(self)
        self.dlp = Dlp(self)
        self.spot_checks = SpotChecks(self)
        self.privacy = PrivacyStore(server.services.db)
        self.knowledge = CompanyKnowledge(self)
        self.oauth = OAuthStore(server.services.db)
        from .releases import ReleaseStore

        self.releases = ReleaseStore(server.services.db)
        from .analysis import Analyzer

        self.analyzer = Analyzer(self)
        self.twins = Twins(self)
        self.orgsync = OrgSync(self)
        self.ops = Ops(self)
        self.breaker = Breaker()
        self.storage = Storage(self)
        self.collab = Collab(self)
        self.docsources = DocSources(self)
        self._http: httpx.AsyncClient | None = None
        self._purged_at = 0.0

    @staticmethod
    def of(request: Request) -> ServerRuntime:
        rt: ServerRuntime = request.app.state.mindpool_server
        return rt

    async def start(self) -> None:
        self.store.ensure_schema()
        self.cluster.ensure_schema()
        self.store.backfill_daily(self.day_of)
        self.releases.ensure_schema()
        self.departments.store.ensure_schema()
        self.minutes.ensure_schema()
        self.live.ensure_schema()
        self.knowledge.ensure_schema()
        self.alerts.ensure_schema()
        self.admin_log.ensure_schema()
        self.knowledge_log.ensure_schema()
        self.privacy.ensure_schema()
        self.oauth.ensure_schema()
        self.twins.ensure_schema()
        self.dlp.ensure_schema()
        self.spot_checks.ensure_schema()
        self.orgsync.ensure_schema()
        self.ops.ensure_schema()
        self.collab.ensure_schema()
        self.docsources.ensure_schema()
        if self.dlp.seed():
            self._announce_check()
        self.analyzer.start()
        self.spot_checks.start()
        self.orgsync.start()
        self.collab.start()
        self.docsources.start()
        self.storage.start()
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=15.0))

    async def stop(self) -> None:
        await self.analyzer.stop()
        await self.spot_checks.stop()
        await self.orgsync.stop()
        await self.ops.stop()
        await self.collab.stop()
        await self.docsources.stop()
        await self.storage.stop()
        await self.twins.stop()
        await self.alerts.stop()
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def _announce_check(self) -> None:
        """First start with the content check: employees read about it and confirm again."""
        if not self.store.list_consents(limit=1):
            return  # nobody confirmed an older notice; the current default says it
        for name, mode in (("default", "work"), ("personal", "personal")):
            policy, _ = self.policy(mode)
            policy.notice_text = with_check_notice(policy.notice_text, mode)
            policy.notice_version += 1
            self.store.put_policy(policy.model_dump(), 0, name=name)

    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=15.0))
        return self._http

    def policy(self, mode: str = "work") -> tuple[WorkPolicy, int]:
        """The policy for ``mode``: work (``default``) or personal."""
        if mode == "personal":
            body, version = self.store.get_policy("personal")
            return (PersonalPolicy.model_validate(body) if body else PersonalPolicy()), version
        body, version = self.store.get_policy()
        return (WorkPolicy.model_validate(body) if body else WorkPolicy()), version

    def policy_for(
        self, user_id: int, mode: str = "work"
    ) -> tuple[WorkPolicy, int, Department | None]:
        """The policy with this person's exception and department settings, and their
        first department."""
        policy, version, dept, _ = self.explain_policy(user_id, mode)
        return policy, version, dept

    def explain_policy(
        self, user_id: int, mode: str = "work"
    ) -> tuple[WorkPolicy, int, Department | None, dict[str, dict[str, str]]]:
        """``policy_for`` plus where each department-level setting came from."""
        base, version = self.policy(mode)
        mine = self.departments.of_user(user_id)

        def pick(o: Any) -> Any:
            return o.personal if mode == "personal" else o.work

        layers: list[tuple[dict[str, str], Any]] = []
        exc = self.departments.store.exception(user_id)
        if exc is not None and exc.active(self.today()):
            layers.append(({"kind": "person", "note": exc.note, "until": exc.until}, pick(exc)))
        layers += [({"kind": "department", "name": d.name}, pick(d.config)) for d in mine]
        policy, sources = explain_policy(base, layers)
        return policy, version, (mine[0] if mine else None), sources

    def company_quota(self) -> CompanyQuota:
        body, _ = self.store.get_policy("company")
        return CompanyQuota.model_validate(body) if body else CompanyQuota()

    def local_midnight(self) -> datetime:
        try:
            tz = ZoneInfo(self.timezone())
        except (ZoneInfoNotFoundError, ValueError):
            tz = ZoneInfo("UTC")
        return datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)

    def today(self) -> str:
        return self.local_midnight().strftime("%Y-%m-%d")

    def month_first(self) -> str:
        return self.local_midnight().strftime("%Y-%m-01")

    def day_of(self, ts: int) -> str:
        return datetime.fromtimestamp(ts, self.local_midnight().tzinfo).strftime("%Y-%m-%d")

    def day_start(self) -> int:
        return int(self.local_midnight().timestamp())

    def month_start(self) -> int:
        return int(self.local_midnight().replace(day=1).timestamp())

    def check_quotas(self, user_id: int, mode: str) -> None:
        """After a call: raise the 80% and 100% alerts it crossed."""
        policy, _, dept = self.policy_for(user_id, mode)
        today = self.local_midnight()
        if policy.daily_token_quota > 0:
            self.alerts.raise_if_crossed(
                scope="user",
                subject=f"{user_id}/{mode}",
                label=self.user_label(user_id),
                period=today.strftime("%Y-%m-%d"),
                used=self.store.daily_tokens(self.today(), user_id=user_id, mode=mode),
                quota=policy.daily_token_quota,
            )
        if dept is not None and dept.config.monthly_token_quota > 0:
            self.alerts.raise_if_crossed(
                scope="department",
                subject=dept.group_id,
                label=dept.name,
                period=today.strftime("%Y-%m"),
                used=self.store.daily_tokens(self.month_first(), department_id=dept.group_id),
                quota=dept.config.monthly_token_quota,
            )

        company = self.company_quota().monthly_token_quota
        if company > 0:
            self.alerts.raise_if_crossed(
                scope="company",
                subject="all",
                label="",
                period=today.strftime("%Y-%m"),
                used=self.store.daily_tokens(self.month_first()),
                quota=company,
            )

    def maybe_purge_records(self) -> None:
        """Apply the retention setting, at most once an hour."""
        t = time.time()
        if t - self._purged_at < 3600:
            return
        self._purged_at = t
        for mode in ("work", "personal"):
            policy, _ = self.policy(mode)
            self.store.purge_records(policy.retention_days, mode)
            self.dlp.purge(policy.retention_days, mode)
            if mode == "work":
                self.knowledge_log.purge(policy.retention_days)

    def provider_rows(self) -> list[Any]:
        rows: list[Any] = self.server.services.provider_repo.list_all()
        return rows

    def timezone(self) -> str:
        cfg = getattr(self.server, "config", None)
        return str(getattr(cfg, "default_timezone", "") or "UTC")

    def user_label(self, user_id: int) -> str:
        if user_id == 0:
            return "（数据已删除的员工）"
        row = self.server.services.user_repo.get(user_id)
        if row is None:
            return f"#{user_id}"
        return str(getattr(row, "display_name", None) or row.username)

    def user_active(self, user_id: int) -> bool:
        row = self.server.services.user_repo.get(user_id)
        return row is not None and not int(getattr(row, "disabled", 0) or 0)
