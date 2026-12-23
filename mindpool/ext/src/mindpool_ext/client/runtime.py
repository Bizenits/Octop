"""Work-instance background loop: enroll, apply the bundle, report usage."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import platform
import socket
import time
import uuid
from typing import Any

import httpx

from .. import catalog as company_catalog
from ..settings import load_settings, mode_label
from ..version import product_version
from .company_rules import CompanyRules
from .company_tools import CompanyTools
from .dlp_notices import DlpNotices
from .memory_rules import ask_before_saving, install_memory_confirmation, with_save_approval
from .projects import install_project_limits, load_projects
from .records import RecordQueue, TurnReader, prepare
from .state import ClientState, load_state, public_view, save_state

logger = logging.getLogger(__name__)

GATEWAY_PROVIDER = "mindpool-gateway"
GATEWAY_DISPLAY_NAME = "公司模型网关"
CLIENT_VERSION_HEADER = "X-Mindpool-Client-Version"
# Harness stamps the conversation (thread) id in this header on every model call.
SESSION_HEADER = "X-Mindpool-Session"
TICKET_HEADER = "X-Mindpool-Ticket"
RELAY_PATH = "/api/mindpool/client/relay/v1"
BACKGROUND = "background"
TICKET_MARGIN = 600
USAGE_BATCH = 200
TELEMETRY_INTERVAL = 60
IDLE_INTERVAL = 10
CATALOG_INTERVAL = 600
STATUS_INTERVAL = 20


NEVER = float("-inf")


def uses_own_key(model: str, company_models: set[str]) -> bool:
    """Whether a usage row's ``<provider>/<model>`` is one the employee brought the key for."""
    if not model or model.startswith(f"{GATEWAY_PROVIDER}/"):
        return False
    return model not in company_models


def _now() -> int:
    return int(time.time())


class ClientRuntime:
    def __init__(self, server: Any) -> None:
        self.server = server
        self.state: ClientState = load_state()
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._http: httpx.AsyncClient | None = None
        self._relay_http: httpx.AsyncClient | None = None
        # monotonic() starts near 0 at boot, so 0.0 would mean "just synced"
        # on a computer that was turned on a moment ago.
        self._last_bundle_at = NEVER
        self._last_telemetry_at = NEVER
        self._last_catalog_at = NEVER
        self._last_status_at = NEVER
        self._status_interval = float(STATUS_INTERVAL)
        # Servers before 1.6.0 have no quick check; then only the bundle sync locks.
        self._status_supported = True
        self._epoch = ""
        self._catalog_lock = asyncio.Lock()
        self._queue: RecordQueue | None = None
        self._reader: TurnReader | None = None
        self.rules = CompanyRules(self)
        self.tools = CompanyTools(self)
        self.dlp_notices = DlpNotices()
        from .live import LiveShare

        self.live = LiveShare(self)

    # ── lifecycle ─────────────────────────────────────────────────────────

    @property
    def server_url(self) -> str:
        return load_settings().server_url

    @property
    def mode(self) -> str:
        """work or personal: which mode on this computer is connected."""
        return "personal" if load_settings().role == "personal" else "work"

    async def start(self) -> None:
        install_session_header()
        self.rules.install()
        self.tools.install()
        install_project_limits()
        install_memory_confirmation()
        ask_before_saving(self.server)
        await self._repair_projects()
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=10.0),
            headers={CLIENT_VERSION_HEADER: product_version()},
        )
        idle = not self.state.device_token and not self.state.locked
        if self.server_url and idle and not self._pending_alive():
            await self.begin_enrollment()
        save_state(self.state)
        if self.state.device_token and self._gateway_provider_present():
            # Rebuild the gateway provider so running experts pick up the
            # session header installed above.
            await self.apply_bundle()
        self._task = asyncio.create_task(self._loop(), name="mindpool-client")
        if self.mode == "work":
            self.live.start()

    async def stop(self) -> None:
        await self.live.stop()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        for client in (self._http, self._relay_http):
            if client is not None:
                await client.aclose()

    async def _repair_projects(self) -> None:
        """Apply the onboarding workaround to experts that were built before it."""
        from .projects import mark_onboarded, remove_nested_marker

        runtime = getattr(self.server, "app_runtime", None)
        if runtime is None:
            return
        registry = runtime.agent_registry
        for project in load_projects():
            if registry.get_row(project.agent_id) is None:
                continue
            try:
                cfg = registry.get_config(project.agent_id)
                mark_onboarded(cfg)
                remove_nested_marker(project, cfg)
                await registry.reload(project.agent_id)
            except Exception:
                logger.exception("mindpool: could not repair project %s", project.project_id)

    def http(self) -> httpx.AsyncClient:
        """Long-timeout client for relayed model calls."""
        if self._relay_http is None:
            self._relay_http = httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=10.0))
        return self._relay_http

    def view(self) -> dict[str, Any]:
        out = public_view(self.state, self.server_url)
        out["live"] = self.live.view()
        return out

    def kick(self) -> None:
        self._last_bundle_at = NEVER
        self._wake.set()

    # ── enrollment ────────────────────────────────────────────────────────

    def _pending_alive(self) -> bool:
        p = self.state.pending
        return bool(p) and int(p.get("expires_at", 0)) > _now()

    def sso_callback_url(self) -> str:
        return f"{self.local_base_url()}/api/mindpool/client/sso/callback"

    async def begin_enrollment(self, sso: bool = True) -> dict[str, Any]:
        """Ask the server for a fresh user code. Drops any old token.

        With ``sso`` the server sends the approving browser back to this
        computer's loopback address, so the sign-in only counts when it was
        done in a browser on this computer.
        """
        url = self.server_url
        if not url:
            self.state.status = "unconfigured"
            return self.view()
        assert self._http is not None
        body = {
            "name": socket.gethostname()[:120],
            "os": f"{platform.system()} {platform.release()}"[:60],
            "client_version": product_version(),
            "instance_id": self.state.instance_id,
            "mode": self.mode,
        }
        if sso:
            body["redirect_uri"] = self.sso_callback_url()
        try:
            resp = await self._http.post(f"{url}/api/mindpool/enroll/start", json=body)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            self.state.status = "not_enrolled"
            self.state.last_error = f"无法连接公司服务器：{exc}"
            save_state(self.state)
            return self.view()
        self.state.device_token = ""
        self.state.device = {}
        self.state.user = {}
        self.state.sessions = {}
        self.state.pending = {
            "device_code": data["device_code"],
            "user_code": data["user_code"],
            "verification_path": data.get("verification_path", ""),
            "expires_at": int(data.get("expires_at", 0)),
            "interval": int(data.get("interval", 5)),
            "sso": sso,
        }
        self.state.status = "pending"
        self.state.last_error = ""
        save_state(self.state)
        self._wake.set()
        return self.view()

    async def _poll_enrollment(self) -> None:
        assert self._http is not None
        p = self.state.pending
        try:
            resp = await self._http.post(
                f"{self.server_url}/api/mindpool/enroll/poll",
                json={"device_code": p["device_code"], "confirm": p.get("confirm", "")},
            )
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            self.state.last_error = f"无法连接公司服务器：{exc}"
            return
        status = data.get("status")
        if status == "approved":
            self.state.device_token = data["device_token"]
            if self.mode == "personal":
                # Personal mode reports usage from this connection on, never
                # the history the employee built up before connecting.
                self.state.usage_cursor = await asyncio.to_thread(self._max_usage_id)
            self.state.device = data.get("device") or {}
            self.state.user = data.get("user") or {}
            self.state.pending = {}
            self.state.status = "enrolled"
            self.state.last_error = ""
            save_state(self.state)
            logger.info("mindpool: enrolled as %s", self.state.user.get("label"))
            self.kick()
        elif status in ("denied", "expired", "not_found", "consumed"):
            self.state.pending = {}
            self.state.status = "not_enrolled"
            self.state.last_error = {
                "denied": "入网请求被拒绝",
                "expired": "入网码已过期，请重新获取",
            }.get(status, "入网请求已失效，请重新获取")
            save_state(self.state)

    async def confirm_sso(self, user_code: str, confirm: str) -> bool:
        """The approving browser came back to this computer; finish enrolling."""
        p = self.state.pending
        if not p or not p.get("sso") or not confirm:
            return False
        if str(p.get("user_code", "")).replace("-", "") != user_code.replace("-", "").upper():
            return False
        p["confirm"] = confirm
        save_state(self.state)
        await self._poll_enrollment()
        return self.state.status == "enrolled"

    # ── bundle ────────────────────────────────────────────────────────────

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.state.device_token}"}

    async def ask_server(self, path: str, body: dict[str, Any]) -> str:
        """POST to the company server with the device token; returns its ``text``."""
        assert self._http is not None
        resp = await self._http.post(
            f"{self.server_url}{path}", json=body, headers=self._auth(), timeout=60.0
        )
        if resp.status_code >= 400:
            raise RuntimeError(_message(resp, f"公司服务器返回 HTTP {resp.status_code}"))
        return str(resp.json().get("text") or "")

    async def server_json(
        self, method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 30.0
    ) -> Any:
        """Call the company server with the device token; raises RuntimeError on refusal."""
        if self._http is None or not self.state.device_token:
            raise RuntimeError("这台电脑还没有完成入网")
        resp = await self._http.request(
            method, f"{self.server_url}{path}", json=body, headers=self._auth(), timeout=timeout
        )
        if resp.status_code >= 400:
            fallback = f"公司服务器返回 HTTP {resp.status_code}"
            with contextlib.suppress(ValueError, AttributeError):
                fallback = str(resp.json().get("message") or fallback)
            raise RuntimeError(_message(resp, fallback))
        return resp.json()

    async def sync_bundle(self) -> None:
        assert self._http is not None
        try:
            resp = await self._http.get(
                f"{self.server_url}/api/mindpool/device/bundle", headers=self._auth()
            )
        except httpx.HTTPError as exc:
            self.state.status = "offline"
            self.state.last_error = f"无法连接公司服务器，先用已缓存的配置：{exc}"
            save_state(self.state)
            return
        if resp.status_code in (401, 403):
            self._lock("locked", _message(resp, f"这台电脑的{mode_label()}已被管理员停用"))
            return
        if resp.status_code == 426:
            self._lock(
                "upgrade_required", _message(resp, f"需要升级客户端后才能继续使用{mode_label()}")
            )
            return
        if resp.status_code >= 400:
            self.state.last_error = f"同步配置失败：HTTP {resp.status_code}"
            save_state(self.state)
            return
        bundle = resp.json()
        # "revision" also changes with the person's department; servers before
        # 1.3.0 do not send it.
        changed = any(
            bundle.get(k) != self.state.bundle.get(k) for k in ("version", "gateway", "revision")
        )
        self.state.bundle = {k: v for k, v in bundle.items() if k not in ("device", "user")}
        self.state.device = bundle.get("device") or self.state.device
        self.state.user = bundle.get("user") or self.state.user
        self.state.status = "enrolled"
        self.state.last_sync_at = _now()
        self.state.last_error = ""
        save_state(self.state)
        if changed or not self._gateway_provider_present():
            await self.apply_bundle()

    async def check_status(self) -> None:
        """Every ~20 seconds: lock at once when revoked; fetch the bundle when it changed."""
        assert self._http is not None
        try:
            resp = await self._http.get(
                f"{self.server_url}/api/mindpool/device/status",
                headers=self.device_headers(),
                timeout=15.0,
            )
        except httpx.HTTPError:
            return  # the bundle sync reports being offline
        if resp.status_code == 404:
            self._status_supported = False
            return
        if resp.status_code in (401, 403):
            self._lock("locked", _message(resp, f"这台电脑的{mode_label()}已被管理员停用"))
            return
        if resp.status_code == 426:
            self._lock(
                "upgrade_required", _message(resp, f"需要升级客户端后才能继续使用{mode_label()}")
            )
            return
        if resp.status_code >= 400:
            return
        data = resp.json()
        self._status_interval = float(
            max(5, min(int(data.get("interval") or STATUS_INTERVAL), 300))
        )
        epoch = str(data.get("epoch") or "")
        if self._epoch and epoch and epoch != self._epoch:
            self._last_bundle_at = time.monotonic()
            await self.sync_bundle()
        self._epoch = epoch

    def _lock(self, status: str, message: str) -> None:
        self.state.status = status
        self.state.last_error = message
        save_state(self.state)
        try:
            self._disable_gateway()
        except Exception:
            logger.exception("mindpool: could not disable the gateway provider")

    def _gateway_provider_present(self) -> bool:
        return self.server.services.provider_repo.get_by_name(GATEWAY_PROVIDER) is not None

    def _disable_gateway(self) -> None:
        repo = self.server.services.provider_repo
        row = repo.get_by_name(GATEWAY_PROVIDER)
        if row is not None:
            repo.update(row.id, enabled=False, api_key=None)

    async def apply_bundle(self) -> None:
        """Point the local instance at the company gateway, as the bundle says."""
        bundle = self.state.bundle
        gw = bundle.get("gateway") or {}
        models = [dict(m) for m in gw.get("models") or []]
        repo = self.server.services.provider_repo
        # Experts call the local relay; it registers the conversation and adds
        # the device token and call ticket. The device token never sits in the
        # provider table.
        base_url = f"{self.local_base_url()}{RELAY_PATH}"
        extra = json.dumps(
            {"display_name": GATEWAY_DISPLAY_NAME, "stream_usage": True}, ensure_ascii=False
        )
        row = repo.get_by_name(GATEWAY_PROVIDER)
        if row is None:
            repo.create(
                name=GATEWAY_PROVIDER,
                kind="openai",
                base_url=base_url,
                api_key=self.state.relay_secret,
                extra_json=extra,
                models_json=json.dumps(models, ensure_ascii=False),
                note=f"由 Mindpool {mode_label()}自动管理",
            )
        else:
            repo.update(
                row.id,
                kind="openai",
                base_url=base_url,
                api_key=self.state.relay_secret,
                extra_json=extra,
                models_json=json.dumps(models, ensure_ascii=False),
                enabled=True,
            )
        locked = bool(bundle.get("lock_model_settings", True))
        if locked:
            for other in repo.list_all():
                if other.name != GATEWAY_PROVIDER and other.enabled:
                    repo.update(other.id, enabled=False)
        self._apply_approvals(bundle)
        rules_changed = self.rules.apply_command_rules()
        rebuild = self.rules.take_connector_change()
        rebuild = self.tools.take_change() or rebuild
        settings = self.server.services.settings_repo
        cur_provider, cur_model = settings.get_active_model()
        ids = [m.get("id") for m in models]
        default = bundle.get("default_model") or (ids[0] if ids else "")
        own_choice = not locked and cur_provider not in ("", None, GATEWAY_PROVIDER)
        if (
            default
            and not own_choice
            and (cur_provider != GATEWAY_PROVIDER or cur_model not in ids)
        ):
            # Keep a model the employee picked with their own key when allowed.
            settings.set_active_model(GATEWAY_PROVIDER, default)
        runtime = getattr(self.server, "app_runtime", None)
        if runtime is not None:
            await self._drop_retired_project_models(runtime.agent_registry, ids)
            await runtime.agent_registry.on_provider_changed(provider_name=GATEWAY_PROVIDER)
            await runtime.agent_registry.on_provider_changed(active_model_changed=True)
            if rebuild:
                await runtime.agent_registry.on_provider_changed()
            elif rules_changed:
                runtime.agent_registry.reload_octop_harnesss()
        logger.info("mindpool: applied policy v%s (%d models)", bundle.get("version"), len(ids))

    async def _drop_retired_project_models(self, registry: Any, ids: list[Any]) -> None:
        """A project whose chosen model the company no longer offers goes back to the default."""
        from .projects import load_projects, save_projects

        projects = load_projects()
        changed = False
        for p in projects:
            if p.model and p.model not in ids:
                p.model = ""
                changed = True
                with contextlib.suppress(Exception):
                    await registry.update(p.agent_id, default_model=None)
        if changed:
            save_projects(projects)

    def _apply_approvals(self, bundle: dict[str, Any]) -> None:
        """Company approval rules: listed tools always wait for the employee."""
        runtime = getattr(self.server, "app_runtime", None)
        if runtime is None:
            return
        tools = [str(t) for t in bundle.get("approval_tools") or ["delete"] if str(t)]
        registry = runtime.agent_registry
        policy = registry.security.load().to_dict()
        hitl = dict(policy.get("hitl") or {})
        wanted = with_save_approval({"enabled": bool(tools), "tools": tools})
        wanted = {k: wanted[k] for k in ("enabled", "tools")}
        if all(hitl.get(k) == v for k, v in wanted.items()):
            return
        hitl.update(wanted)
        hitl.setdefault("allowed_decisions", ["approve", "reject"])
        policy["hitl"] = hitl
        registry.save_security(policy)

    def local_base_url(self) -> str:
        cfg = getattr(self.server, "config", None)
        port = int(getattr(cfg, "port", 8088) or 8088)
        return f"http://127.0.0.1:{port}"

    def gateway_url(self) -> str:
        gw = self.state.bundle.get("gateway") or {}
        return f"{self.server_url}{gw.get('base_url', '/api/mindpool/gw/v1')}"

    def device_headers(self) -> dict[str, str]:
        return {**self._auth(), CLIENT_VERSION_HEADER: product_version()}

    # ── work sessions ─────────────────────────────────────────────────────

    def project_alias_for_thread(self, thread_id: str) -> str:
        from .projects import load_projects

        row = self.server.services.thread_repo.get(thread_id) if thread_id else None
        agent_id = str(getattr(row, "agent_id", "") or "")
        for p in load_projects():
            if p.agent_id == agent_id:
                return p.alias
        return ""

    async def ticket_for(self, conversation_id: str, *, renew: bool = False) -> str:
        """Call ticket for a conversation, registering it with the server first if needed."""
        assert self._http is not None
        key = conversation_id or BACKGROUND
        cached = self.state.sessions.get(key)
        # Titles and memory notes share one session; its name tells the server so.
        prefix = "" if conversation_id else f"{BACKGROUND}-"
        if cached and not renew and int(cached.get("expires_at", 0)) - TICKET_MARGIN > _now():
            return str(cached["ticket"])
        session_id = str(cached["session_id"]) if cached else ""
        if not session_id or not session_id.startswith(prefix):
            session_id = prefix + uuid.uuid4().hex
        alias = self.project_alias_for_thread(conversation_id)
        resp = await self._http.post(
            f"{self.server_url}/api/mindpool/device/sessions",
            json={"session_id": session_id, "project_alias": alias},
            headers=self._auth(),
        )
        if resp.status_code in (401, 403):
            self._lock("locked", _message(resp, f"这台电脑的{mode_label()}已被管理员停用"))
            raise SessionRefused(self.state.last_error)
        if resp.status_code == 426:
            self._lock("upgrade_required", _message(resp, "需要升级客户端"))
            raise SessionRefused(self.state.last_error)
        resp.raise_for_status()
        data = resp.json()
        self.state.sessions[key] = {
            "session_id": session_id,
            "ticket": data["ticket"],
            "expires_at": int(data["expires_at"]),
            "alias": alias,
        }
        now = _now()
        self.state.sessions = {
            k: v
            for k, v in self.state.sessions.items()
            if int(v.get("expires_at", 0)) > now - 7 * 86400
        }
        save_state(self.state)
        return str(data["ticket"])

    def mark_offline(self, error: str) -> None:
        if self.state.status == "enrolled":
            self.state.status = "offline"
        self.state.last_error = f"无法连接公司服务器：{error}"
        save_state(self.state)
        self._wake.set()

    # ── usage reporting ───────────────────────────────────────────────────

    def _max_usage_id(self) -> int:
        with self.server.services.db.connect() as conn:
            r = conn.execute("SELECT COALESCE(MAX(id), 0) AS n FROM usage_log").fetchone()
        return int(dict(r)["n"])

    def _usage_rows(self) -> list[dict[str, Any]]:
        with self.server.services.db.connect() as conn:
            rows = conn.execute(
                "SELECT id, ts, agent_id, thread_id, model, input_tokens, output_tokens, "
                "total_tokens, model_calls, source FROM usage_log WHERE id > ? ORDER BY id LIMIT ?",
                (self.state.usage_cursor, USAGE_BATCH),
            ).fetchall()
        return [dict(r) for r in rows]

    def _title(self, thread_id: str, cache: dict[str, str]) -> str:
        if not thread_id:
            return ""
        if thread_id not in cache:
            row = self.server.services.thread_repo.get(thread_id)
            cache[thread_id] = str(getattr(row, "title", "") or "") if row else ""
        return cache[thread_id]

    async def meter_own_models(self) -> None:
        """Have models with the employee's own key return token counts.

        Upstream leaves ``stream_usage`` off for custom addresses. Those turns
        then never reach ``usage_log``, and usage has to be reported for own
        keys as well.
        """
        if self.state.bundle.get("lock_model_settings", True):
            return
        from octop.infra.agents.providers.store import KIND_TO_PROTOCOL, merge_stream_usage_extra

        repo = self.server.services.provider_repo
        for row in await asyncio.to_thread(repo.list_all):
            if row.name == GATEWAY_PROVIDER or not row.enabled:
                continue
            if KIND_TO_PROTOCOL.get(row.kind, row.kind) != "openai":
                continue  # other protocols always return counts
            extra = json.loads(row.extra_json or "{}")
            if extra.get("stream_usage") is True:
                continue
            repo.update(row.id, extra_json=merge_stream_usage_extra(row.extra_json, True))
            runtime = getattr(self.server, "app_runtime", None)
            if runtime is not None:
                await runtime.agent_registry.on_provider_changed(provider_name=row.name)

    async def push_usage(self) -> None:
        assert self._http is not None
        bundle = self.state.bundle or {}
        if self.mode == "personal" and self.state.notice_pending:
            return  # nothing leaves personal mode before the employee confirms
        await self.meter_own_models()
        level = bundle.get("record_level") or "metadata"
        if not bundle.get("upload_records", True):
            level = "metadata"  # usage only: no conversation titles
        while True:
            rows = self._usage_rows()
            if not rows:
                return
            titles: dict[str, str] = {}
            aliases = {p.agent_id: p.alias for p in load_projects()}
            company = {str(m.get("id")) for m in (bundle.get("gateway") or {}).get("models") or []}
            events = []
            for r in rows:
                payload = {k: r[k] for k in r if k not in ("id", "ts")}
                payload["project_alias"] = aliases.get(str(r["agent_id"]), "")
                # The gateway meters company models; these calls it never sees.
                payload["own_key"] = uses_own_key(str(r["model"] or ""), company)
                if level in ("summary", "full"):
                    payload["title"] = self._title(str(r["thread_id"]), titles)
                events.append(
                    {
                        "local_id": f"usage:{r['id']}",
                        "ts": int(r["ts"]),
                        "kind": "usage",
                        "level": level,
                        "payload": payload,
                    }
                )
            try:
                resp = await self._http.post(
                    f"{self.server_url}/api/mindpool/device/events",
                    json={"events": events},
                    headers=self._auth(),
                )
            except httpx.HTTPError:
                return  # retried on the next tick; rows stay in usage_log
            if resp.status_code in (401, 403):
                self._lock("locked", _message(resp, f"这台电脑的{mode_label()}已被管理员停用"))
                return
            if resp.status_code >= 400:
                return
            self.state.usage_cursor = int(rows[-1]["id"])
            self.state.events_sent += len(events)
            save_state(self.state)

    # ── work records ──────────────────────────────────────────────────────

    def queue(self) -> RecordQueue:
        if self._queue is None:
            self._queue = RecordQueue()
        return self._queue

    def reader(self) -> TurnReader:
        if self._reader is None:
            from .routes import checkpoint_root

            registry = self.server.app_runtime.agent_registry

            def info(thread_id: str) -> tuple[str, str]:
                row = self.server.services.thread_repo.get(thread_id)
                if row is None:
                    return "", ""
                return str(getattr(row, "title", "") or ""), str(getattr(row, "agent_id", "") or "")

            self._reader = TurnReader(
                self.server.services.db, info, lambda p: checkpoint_root(p, registry)
            )
        return self._reader

    async def confirm_notice(self, version: int) -> None:
        """The employee read the notice: tell the server, then start recording."""
        assert self._http is not None
        resp = await self._http.post(
            f"{self.server_url}/api/mindpool/device/consent",
            json={"version": version},
            headers=self._auth(),
        )
        if resp.status_code >= 400:
            raise RuntimeError(_message(resp, "公司服务器没有收到确认"))
        if self.mode == "personal" and self.state.notice_confirmed == 0:
            self.state.usage_cursor = await asyncio.to_thread(self._max_usage_id)
        self.state.notice_confirmed = max(self.state.notice_confirmed, version)
        if self.state.records_cursor < 0 or self.mode == "personal":
            # Only turns from now on: nothing from before this confirmation.
            # Personal mode starts over each time, because collection may have
            # been off under the notice confirmed before.
            self.state.records_cursor = await asyncio.to_thread(self.reader().max_row_id)
        save_state(self.state)
        self._wake.set()

    async def push_records(self) -> None:
        assert self._http is not None
        if self.state.records_cursor < 0 or self.state.notice_pending:
            return
        bundle = self.state.bundle or {}
        if not bundle.get("record_level") or not bundle.get("upload_records", True):
            return
        reader = self.reader()
        while True:
            raw, cursor = await asyncio.to_thread(reader.read, self.state.records_cursor)
            if raw:
                await asyncio.to_thread(self.queue().put, prepare(raw, bundle))
            if cursor == self.state.records_cursor:
                break
            self.state.records_cursor = cursor
            save_state(self.state)
        while True:
            batch = await asyncio.to_thread(self.queue().peek)
            if not batch:
                return
            try:
                resp = await self._http.post(
                    f"{self.server_url}/api/mindpool/device/records",
                    json={"records": [r for _, r in batch]},
                    headers=self._auth(),
                )
            except httpx.HTTPError:
                return  # stays queued for the next tick
            if resp.status_code in (401, 403):
                self._lock("locked", _message(resp, f"这台电脑的{mode_label()}已被管理员停用"))
                return
            if resp.status_code >= 400:
                return
            await asyncio.to_thread(self.queue().drop, [i for i, _ in batch])
            self.state.records_sent += len(batch)
            save_state(self.state)

    # ── company catalog (skill packages and experts) ──────────────────────

    async def sync_catalog(self) -> None:
        """Fetch the catalog, install required items, update what is installed."""
        assert self._http is not None
        try:
            resp = await self._http.get(
                f"{self.server_url}/api/mindpool/device/catalog", headers=self._auth()
            )
        except httpx.HTTPError:
            return
        if resp.status_code in (401, 403):
            self._lock("locked", _message(resp, f"这台电脑的{mode_label()}已被管理员停用"))
            return
        if resp.status_code >= 400:
            return
        items = list((resp.json() or {}).get("items") or [])
        self.state.catalog = items
        save_state(self.state)
        errors = []
        for item in items:
            key = f"{item['kind']}:{item['ref_id']}"
            have = self.state.catalog_installed.get(key)
            if (item.get("required") and have is None) or (
                have and have.get("hash") != item.get("hash")
            ):
                try:
                    await self.install_item(item["kind"], item["ref_id"])
                except Exception as exc:  # one broken item must not stop the others
                    errors.append(f"{item.get('name')}: {exc}")
        self.state.catalog_error = "；".join(errors)[:500]
        save_state(self.state)

    async def install_item(self, kind: str, ref_id: str) -> dict[str, Any]:
        assert self._http is not None
        async with self._catalog_lock:
            resp = await self._http.get(
                f"{self.server_url}/api/mindpool/device/catalog/{kind}/{ref_id}",
                headers=self._auth(),
            )
            if resp.status_code >= 400:
                raise RuntimeError(_message(resp, f"公司服务器返回 HTTP {resp.status_code}"))
            bundle = resp.json()
            key = f"{kind}:{ref_id}"
            have = self.state.catalog_installed.get(key) or {}
            local_id = await asyncio.to_thread(
                company_catalog.install, self.server, bundle, have.get("local_id")
            )
            if kind == "skill_package" and self.server.app_runtime is not None:
                with contextlib.suppress(Exception):
                    await self.server.app_runtime.agent_registry.refresh_agents_for_package(
                        local_id
                    )
            entry = {
                "local_id": local_id,
                "hash": bundle.get("hash"),
                "name": (bundle.get("meta") or {}).get("name", ""),
                "installed_at": _now(),
            }
            self.state.catalog_installed[key] = entry
            save_state(self.state)
            return entry

    # ── loop ──────────────────────────────────────────────────────────────

    async def _tick(self) -> float:
        if not self.server_url:
            self.state.status = "unconfigured"
            return IDLE_INTERVAL
        if self.state.locked:
            return IDLE_INTERVAL * 6
        if not self.state.device_token:
            if self._pending_alive():
                await self._poll_enrollment()
                return float(self.state.pending.get("interval", 5)) if self.state.pending else 1
            if self.state.pending:
                self.state.pending = {}
                self.state.status = "not_enrolled"
                self.state.last_error = "入网码已过期，请重新获取"
                save_state(self.state)
            return IDLE_INTERVAL
        now = time.monotonic()
        refresh = float(self.state.bundle.get("refresh_seconds") or 300)
        if now - self._last_bundle_at >= refresh or self.state.status == "offline":
            self._last_bundle_at = now
            await self.sync_bundle()
        if (
            self._status_supported
            and not self.state.locked
            and self.state.status == "enrolled"
            and now - self._last_status_at >= self._status_interval
        ):
            self._last_status_at = now
            await self.check_status()
        if not self.state.locked and now - self._last_telemetry_at >= TELEMETRY_INTERVAL:
            self._last_telemetry_at = now
            await self.push_usage()
            if not self.state.locked:
                await self.push_records()
        if not self.state.locked and now - self._last_catalog_at >= CATALOG_INTERVAL:
            self._last_catalog_at = now
            await self.sync_catalog()
        if self.state.status == "offline":
            return 30.0
        if self._status_supported and not self.state.locked:
            return self._status_interval
        return float(TELEMETRY_INTERVAL)

    async def _loop(self) -> None:
        while True:
            try:
                delay = await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("mindpool client tick failed")
                delay = IDLE_INTERVAL
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=delay)


class SessionRefused(Exception):
    """The server refused to register a work session (device revoked, upgrade needed)."""


def install_session_header() -> None:
    """Have harness stamp the conversation id on every gateway call.

    Upstream only turns ``ProviderConfig.session_header`` on for Magpie and
    OpenCode. Wrapping the lookup in the one module that builds provider
    configs adds the Mindpool gateway without touching Octop's files.
    """
    from octop.infra.agents.providers import store

    current = store.session_header_for_provider
    if getattr(current, "_mindpool", False):
        return

    def lookup(provider_name: Any, base_url: Any = None, extra: Any = None) -> str | None:
        if str(provider_name or "") == GATEWAY_PROVIDER:
            return SESSION_HEADER
        found: str | None = current(provider_name, base_url, extra=extra)
        return found

    lookup._mindpool = True  # type: ignore[attr-defined]
    store.session_header_for_provider = lookup


def _message(resp: httpx.Response, fallback: str) -> str:
    try:
        data = resp.json()
    except ValueError:
        return fallback
    code = data.get("code") if isinstance(data, dict) else None
    return {
        "device_revoked": f"这台电脑的{mode_label()}已被管理员停用，需要重新连接公司",
        "user_disabled": "你的公司账号已停用",
        "upgrade_required": f"需要升级客户端后才能继续使用{mode_label()}",
    }.get(str(code), fallback)
