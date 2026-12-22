"""Company limits on a work instance: allowed connectors and dangerous commands.

Both apply only to work mode while the computer is connected. They wrap the few
upstream calls everything goes through, so an employee cannot get around them
from a settings page, and Octop's own files stay untouched.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .runtime import ClientRuntime

CUSTOM_MCP = "custom-mcp"
BLOCKED_STATUS = "company_blocked"
_RULE_PATHS = ("/api/admin/security/tool-guard/rules",)
_WRITE_PREFIXES = ("/api/connectors/auth/", "/api/connectors/oauth/")

# The instance the wrappers ask; set by install() (one per process).
_active: CompanyRules | None = None


def _refused(kind: str) -> str:
    return f"公司没有开放这个连接器（{kind}），需要时请联系管理员"


class CompanyRules:
    def __init__(self, rt: ClientRuntime) -> None:
        self._rt = rt
        self._built_with: frozenset[str] | None = None

    @property
    def managed(self) -> bool:
        return self._rt.mode == "work" and bool(self._rt.state.bundle)

    # ── connectors ────────────────────────────────────────────────────────

    def allowed_connectors(self) -> frozenset[str] | None:
        """Allowed connector kinds, or ``None`` for all."""
        if not self.managed:
            return None
        listed = self._rt.state.bundle.get("connectors")
        return None if listed is None else frozenset(str(k) for k in listed)

    def connector_allowed(self, kind: str) -> bool:
        allowed = self.allowed_connectors()
        return allowed is None or kind in allowed

    def take_connector_change(self) -> bool:
        """Whether running experts were built with another list than the current one."""
        current = self.allowed_connectors()
        changed = current != self._built_with
        self._built_with = current
        return changed

    # ── dangerous commands ────────────────────────────────────────────────

    def guard_policy(self) -> dict[str, Any] | None:
        mode = self._rt.state.bundle.get("command_guard") if self.managed else None
        return {"enabled": True, "mode": mode} if mode else None

    def rules_yaml(self) -> str:
        import yaml
        from octop_harness.security.tool_guard.rule_guardian import read_bundled_rules_yaml

        text = str(read_bundled_rules_yaml())
        rules = [
            {
                "id": f"COMPANY_RULE_{i}",
                "tools": ["bash", "execute"],
                "params": ["command"],
                "category": "command_injection",
                "severity": "CRITICAL",
                "patterns": [r["pattern"]],
                "description": r.get("description") or "公司禁用的命令",
                "remediation": "这条命令受公司规则限制，需要时请联系管理员",
            }
            for i, r in enumerate(self._rt.state.bundle.get("command_rules") or [], start=1)
        ]
        if not rules:
            return text
        extra = yaml.safe_dump(rules, allow_unicode=True, sort_keys=False)
        return f"{text.rstrip()}\n\n# Company rules\n{extra}"

    def apply_command_rules(self) -> bool:
        """Write the company's rules and mode; returns whether running experts need them."""
        guard = self.guard_policy()
        runtime = getattr(self._rt.server, "app_runtime", None)
        if guard is None or runtime is None:
            return False
        registry = runtime.agent_registry
        store = registry.tool_guard_rules
        text = self.rules_yaml()
        changed = bool(store.read_text() != text)
        if changed:
            _, errors = store.save_text(text)
            if errors:
                raise RuntimeError(f"company command rules: {'; '.join(errors)}")
        policy = registry.security.load().to_dict()
        if policy.get("tool_guard") != guard:
            registry.save_security(policy)  # the wrapper below puts the company's mode in
        return changed

    # ── settings pages ────────────────────────────────────────────────────

    def refuse(self, path: str) -> str:
        """Why a write to ``path`` is not allowed on this computer; "" when it is."""
        if not self.managed:
            return ""
        if path.startswith(_RULE_PATHS):
            return "危险命令规则由公司统一下发，不能在这里修改"
        if path.startswith("/api/connectors/custom-mcp") and not self.connector_allowed(CUSTOM_MCP):
            return _refused("自定义 MCP")
        for prefix in _WRITE_PREFIXES:
            if path.startswith(prefix):
                kind = path[len(prefix) :].split("/", 1)[0]
                if kind not in ("start", "callback") and not self.connector_allowed(kind):
                    return _refused(kind)
        return ""

    def install(self) -> None:
        global _active
        first = _active is None
        _active = self
        if first:
            _wrap_connectors()
            _wrap_security()


def _allowed(kind: str) -> bool:
    return _active is None or _active.connector_allowed(kind)


def _wrap_connectors() -> None:
    from octop.api.routers import connectors as routes
    from octop.infra.connectors.service import ConnectorService
    from octop.infra.db.repos.connectors import ConnectorRepo
    from octop.infra.errors import ErrorCode, OctopError

    create = ConnectorRepo.create
    list_visible = ConnectorRepo.list_visible
    list_by_kind = ConnectorRepo.list_by_kind
    custom_servers = ConnectorService.get_custom_servers
    instances = ConnectorService.list_instances_for_api
    catalog = routes.list_catalog

    def _create(self: Any, **kw: Any) -> str:
        if not _allowed(str(kw.get("kind"))):
            raise OctopError(ErrorCode.FORBIDDEN, _refused(str(kw.get("kind"))), status=403)
        return str(create(self, **kw))

    def _list_visible(self: Any, user_id: int) -> list[Any]:
        # Everything that builds an expert's tools skips rows that are not active.
        return [
            r if _allowed(r.kind) else dataclasses.replace(r, status=BLOCKED_STATUS)
            for r in list_visible(self, user_id)
        ]

    def _list_by_kind(self: Any, kind: str) -> list[Any]:
        return list_by_kind(self, kind) if _allowed(kind) else []

    def _custom_servers(self: Any, user_id: int) -> dict[str, Any]:
        return custom_servers(self, user_id) if _allowed(CUSTOM_MCP) else {}

    def _instances(self: Any, user_id: int) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = instances(self, user_id)
        for row in rows:
            if not _allowed(str(row.get("kind") or "")):
                row["status"] = BLOCKED_STATUS
                row["usable"] = False
        return rows

    def _catalog() -> Any:
        return [e for e in catalog() if _allowed(e.kind)]

    for owner, name, fn in (
        (ConnectorRepo, "create", _create),
        (ConnectorRepo, "list_visible", _list_visible),
        (ConnectorRepo, "list_by_kind", _list_by_kind),
        (ConnectorService, "get_custom_servers", _custom_servers),
        (ConnectorService, "list_instances_for_api", _instances),
        (routes, "list_catalog", _catalog),
    ):
        setattr(owner, name, fn)


def _wrap_security() -> None:
    """The company's command guard wins over the instance's and each expert's own setting."""
    from octop_harness.security.models import SecurityPolicy

    from octop.infra.agents.security.policy_store import SecuritySettingsStore

    save = SecuritySettingsStore.save
    merge = SecurityPolicy.merge

    def _save(self: Any, policy: Any) -> Any:
        guard = _active.guard_policy() if _active is not None else None
        if guard is not None:
            data = policy if isinstance(policy, dict) else policy.to_dict()
            policy = {**data, "tool_guard": guard}
        return save(self, policy)

    def _merge(cls: Any, base: Any, override: dict[str, Any] | None) -> Any:
        if override and _active is not None and _active.guard_policy() is not None:
            override = {k: v for k, v in override.items() if k not in ("tool_guard", "hitl")}
        return merge(base, override)

    setattr(SecuritySettingsStore, "save", _save)  # noqa: B010
    setattr(SecurityPolicy, "merge", classmethod(_merge))  # noqa: B010
