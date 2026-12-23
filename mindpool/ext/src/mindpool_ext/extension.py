"""``octop.extensions`` entry point: picks the role for this data directory."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter

from octop.infra.extensions import PublicPaths

from . import __version__
from .settings import load_settings
from .version import product_version

logger = logging.getLogger(__name__)

info_router = APIRouter(prefix="/api/mindpool", tags=["mindpool"])


@info_router.get("/info", summary="Which Mindpool role this instance runs")
async def info() -> dict[str, Any]:
    s = load_settings()
    return {"role": s.role, "version": product_version(), "extension": __version__}


_UPGRADE_PATHS = ("/api/update/upgrade", "/api/update/check", "/api/update/restart")
_UPGRADE_MESSAGE = (
    "Mindpool 由公司统一升级，不从 Octop 拉取新版本：桌面客户端从公司服务器检查更新；"
    "服务端请更新 Mindpool 的 Docker 镜像。"
)


def _block_upstream_upgrade(app: Any) -> None:
    """Upstream upgrades itself from PyPI, which would replace Mindpool with plain Octop."""
    from starlette.requests import Request
    from starlette.responses import JSONResponse

    @app.middleware("http")  # type: ignore[untyped-decorator]
    async def _no_pypi_upgrade(request: Request, call_next: Any) -> Any:
        if request.method == "POST" and request.url.path in _UPGRADE_PATHS:
            return JSONResponse(
                status_code=409,
                content={"error": {"code": "MINDPOOL_MANAGED", "message": _UPGRADE_MESSAGE}},
            )
        return await call_next(request)


class MindpoolExtension:
    """Octop runs ``on_startup`` before it builds the app, so the runtimes are
    created by whichever hook comes first and shared with the other."""

    def __init__(self) -> None:
        self.settings = load_settings()
        self._server_rt: Any = None
        self._client_rt: Any = None

    def _ensure_runtime(self, server: Any) -> None:
        role = self.settings.role
        if role == "server" and self._server_rt is None:
            from .server.runtime import ServerRuntime

            self._server_rt = ServerRuntime(server)
        elif role in ("work", "personal") and self._client_rt is None:
            from .client.runtime import ClientRuntime
            from .client.upstream_fixes import install_bootstrap_marker_fix

            install_bootstrap_marker_fix()
            self._client_rt = ClientRuntime(server)

    async def on_startup(self, server: Any) -> None:
        self._ensure_runtime(server)
        if self._server_rt is not None:
            await self._server_rt.start()
        if self._client_rt is not None:
            await self._client_rt.start()

    async def on_shutdown(self, server: Any) -> None:
        if self._client_rt is not None:
            await self._client_rt.stop()
        if self._server_rt is not None:
            await self._server_rt.stop()

    def configure_app(self, app: Any, server: Any) -> None:
        app.include_router(info_router)
        if self.settings.role is not None:
            _block_upstream_upgrade(app)
        self._ensure_runtime(server)
        role = self.settings.role
        if role == "server":
            from .server import (
                collab_routes,
                compliance_routes,
                department_routes,
                gateway,
                live_routes,
                mcp_routes,
                minutes_routes,
                ops_routes,
                org_routes,
                privacy_routes,
                releases,
                reliability_routes,
                routes,
                twin_routes,
            )
            from .server.access import install_access
            from .server.admin_log import install_admin_log

            app.state.mindpool_server = self._server_rt
            install_access(app, self._server_rt)
            install_admin_log(app, self._server_rt)
            app.include_router(routes.router)
            app.include_router(routes.admin)
            app.include_router(department_routes.admin)
            app.include_router(department_routes.team)
            app.include_router(privacy_routes.admin)
            app.include_router(compliance_routes.mine)
            app.include_router(compliance_routes.admin)
            app.include_router(mcp_routes.public)
            app.include_router(mcp_routes.router)
            app.include_router(mcp_routes.admin)
            app.include_router(twin_routes.mine)
            app.include_router(twin_routes.admin)
            app.include_router(org_routes.device)
            app.include_router(org_routes.admin)
            app.include_router(ops_routes.device)
            app.include_router(ops_routes.admin)
            app.include_router(collab_routes.router)
            app.include_router(collab_routes.admin)
            app.include_router(reliability_routes.admin)
            app.include_router(minutes_routes.mine)
            app.include_router(minutes_routes.public)
            app.include_router(minutes_routes.device)
            app.include_router(live_routes.mine)
            app.include_router(live_routes.device)
            app.include_router(gateway.router)
            app.include_router(releases.public)
            app.include_router(releases.admin)
        elif role in ("work", "personal"):
            from .client import routes as client_routes

            app.state.mindpool_client = self._client_rt
            from .client import relay

            app.include_router(client_routes.router)
            app.include_router(client_routes.projects_router)
            app.include_router(relay.router)
            client_routes.install_lock_middleware(app, self._client_rt)
        logger.info("mindpool %s: role=%s", product_version(), role or "off (plain personal)")

    def public_paths(self) -> PublicPaths:
        exact = ["/api/mindpool/info"]
        prefixes: list[str] = []
        if self.settings.role == "server":
            exact += ["/api/mindpool/enroll/start", "/api/mindpool/enroll/poll"]
            # These check their own tokens; the rest of /oauth/ needs a sign-in.
            exact += [
                "/api/mindpool/mcp/knowledge",
                "/api/mindpool/oauth/register",
                "/api/mindpool/oauth/token",
                "/api/mindpool/oauth/revoke",
                # Feishu's sign-in sends the employee back here; it checks its own state.
                "/api/mindpool/feishu/callback",
            ]
            prefixes += ["/api/mindpool/device/", "/api/mindpool/gw/", "/api/mindpool/desktop/"]
        elif self.settings.role in ("work", "personal"):
            # The relay checks its own key and only answers loopback callers.
            prefixes += ["/api/mindpool/client/relay/"]
            exact += ["/api/mindpool/client/sso/callback"]
        return PublicPaths(
            exact=tuple(exact),
            prefixes=tuple(prefixes),
            setup_exact=("/api/mindpool/info",),
        )


extension = MindpoolExtension()
