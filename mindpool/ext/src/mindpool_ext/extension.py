"""``octop.extensions`` entry point: picks the role for this data directory."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter

from octop.infra.extensions import PublicPaths

from . import __version__
from .settings import load_settings

logger = logging.getLogger(__name__)

info_router = APIRouter(prefix="/api/mindpool", tags=["mindpool"])


@info_router.get("/info", summary="Which Mindpool role this instance runs")
async def info() -> dict[str, Any]:
    s = load_settings()
    return {"role": s.role, "version": __version__}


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
        elif role == "work" and self._client_rt is None:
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
        self._ensure_runtime(server)
        role = self.settings.role
        if role == "server":
            from .server import gateway, routes

            app.state.mindpool_server = self._server_rt
            app.include_router(routes.router)
            app.include_router(routes.admin)
            app.include_router(gateway.router)
        elif role == "work":
            from .client import routes as client_routes

            app.state.mindpool_client = self._client_rt
            from .client import relay

            app.include_router(client_routes.router)
            app.include_router(client_routes.projects_router)
            app.include_router(relay.router)
            client_routes.install_lock_middleware(app, self._client_rt)
        logger.info("mindpool %s: role=%s", __version__, role or "off (personal)")

    def public_paths(self) -> PublicPaths:
        exact = ["/api/mindpool/info"]
        prefixes: list[str] = []
        if self.settings.role == "server":
            exact += ["/api/mindpool/enroll/start", "/api/mindpool/enroll/poll"]
            prefixes += ["/api/mindpool/device/", "/api/mindpool/gw/"]
        elif self.settings.role == "work":
            # The relay checks its own key and only answers loopback callers.
            prefixes += ["/api/mindpool/client/relay/"]
            exact += ["/api/mindpool/client/sso/callback"]
        return PublicPaths(
            exact=tuple(exact),
            prefixes=tuple(prefixes),
            setup_exact=("/api/mindpool/info",),
        )


extension = MindpoolExtension()
