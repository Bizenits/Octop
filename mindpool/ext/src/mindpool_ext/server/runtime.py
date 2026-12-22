"""Per-process state of the server role, reachable from any route."""

from __future__ import annotations

import time
from typing import Any

import httpx
from fastapi import Request

from .policy import PersonalPolicy, WorkPolicy
from .store import MindpoolStore


class ServerRuntime:
    def __init__(self, server: Any) -> None:
        self.server = server
        self.store = MindpoolStore(server.services.db)
        from .releases import ReleaseStore

        self.releases = ReleaseStore(server.services.db)
        from .analysis import Analyzer

        self.analyzer = Analyzer(self)
        self._http: httpx.AsyncClient | None = None
        self._purged_at = 0.0

    @staticmethod
    def of(request: Request) -> ServerRuntime:
        rt: ServerRuntime = request.app.state.mindpool_server
        return rt

    async def start(self) -> None:
        self.store.ensure_schema()
        self.releases.ensure_schema()
        self.analyzer.start()
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=15.0))

    async def stop(self) -> None:
        await self.analyzer.stop()
        if self._http is not None:
            await self._http.aclose()
            self._http = None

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

    def maybe_purge_records(self) -> None:
        """Apply the retention setting, at most once an hour."""
        t = time.time()
        if t - self._purged_at < 3600:
            return
        self._purged_at = t
        for mode in ("work", "personal"):
            policy, _ = self.policy(mode)
            self.store.purge_records(policy.retention_days, mode)

    def provider_rows(self) -> list[Any]:
        rows: list[Any] = self.server.services.provider_repo.list_all()
        return rows

    def timezone(self) -> str:
        cfg = getattr(self.server, "config", None)
        return str(getattr(cfg, "default_timezone", "") or "UTC")

    def user_label(self, user_id: int) -> str:
        row = self.server.services.user_repo.get(user_id)
        if row is None:
            return f"#{user_id}"
        return str(getattr(row, "display_name", None) or row.username)

    def user_active(self, user_id: int) -> bool:
        row = self.server.services.user_repo.get(user_id)
        return row is not None and not int(getattr(row, "disabled", 0) or 0)
