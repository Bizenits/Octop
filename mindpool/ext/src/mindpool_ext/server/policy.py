"""Work policy: what an enrolled work instance may use, and how it reports.

The admin edits one ``default`` policy. The bundle a device downloads is the
policy plus the resolved model list and the gateway address.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RecordLevel = Literal["metadata", "summary"]

# Fields copied from a server model entry into the bundle, so the work instance
# shows the same context window and capabilities.
_MODEL_META = ("name", "context_window", "max_tokens", "max_input_tokens", "input", "reasoning")


class ModelRoute(BaseModel):
    id: str = Field(description="Model id the work instance sees.")
    provider: str = Field(description="Server provider name that holds the key.")
    model: str = Field(description="Model id at that provider.")
    name: str | None = Field(default=None, description="Display name.")


class WorkPolicy(BaseModel):
    models: list[ModelRoute] = Field(
        default_factory=list,
        description="Models offered to work instances. Empty: every OpenAI-protocol "
        "chat model configured on this server.",
    )
    default_model: str = Field(default="", description="Model id preselected on devices.")
    daily_token_quota: int = Field(
        default=0, ge=0, description="Tokens per user per day through the gateway; 0 = no limit."
    )
    record_level: RecordLevel = Field(
        default="summary",
        description="metadata: who, when, model, tokens. summary: also the task title.",
    )
    refresh_seconds: int = Field(default=300, ge=30, le=86400)
    min_client_version: str = Field(default="0.1.0")
    lock_model_settings: bool = Field(
        default=True, description="Block model and provider changes on work instances."
    )
    approval_tools: list[str] = Field(
        default_factory=lambda: ["delete"],
        description="Tools that wait for the employee's approval on every call.",
    )


def _is_openai_protocol(kind: str) -> bool:
    from octop.infra.agents.providers.store import KIND_TO_PROTOCOL

    # Azure needs deployment URLs and an api-key header; not routed yet.
    return kind != "azure" and KIND_TO_PROTOCOL.get(kind, kind) == "openai"


def server_chat_models(provider_rows: list[Any]) -> list[dict[str, Any]]:
    """OpenAI-protocol chat models configured on this server, with metadata."""
    from octop.infra.agents.providers.resolved import list_resolved_models

    return [
        m for m in list_resolved_models(provider_rows) if _is_openai_protocol(m["provider_kind"])
    ]


def resolve_routes(policy: WorkPolicy, provider_rows: list[Any]) -> list[dict[str, Any]]:
    """The bundle's model list: ``id``, ``provider``, ``model`` plus display metadata."""
    available = server_chat_models(provider_rows)
    by_key = {(m["provider_name"], m["model"]): m for m in available}
    routes: list[dict[str, Any]] = []
    if policy.models:
        for r in policy.models:
            meta = by_key.get((r.provider, r.model))
            if meta is None:
                continue  # provider removed or not OpenAI-compatible
            entry: dict[str, Any] = {"id": r.id, "provider": r.provider, "model": r.model}
            entry.update({k: meta.get(k) for k in _MODEL_META if meta.get(k) is not None})
            if r.name:
                entry["name"] = r.name
            routes.append(entry)
        return routes
    counts: dict[str, int] = {}
    for m in available:
        counts[m["model"]] = counts.get(m["model"], 0) + 1
    for m in available:
        mid = m["model"] if counts[m["model"]] == 1 else f"{m['provider_name']}:{m['model']}"
        auto: dict[str, Any] = {"id": mid, "provider": m["provider_name"], "model": m["model"]}
        auto.update({k: m.get(k) for k in _MODEL_META if m.get(k) is not None})
        routes.append(auto)
    return routes


def build_bundle(
    policy: WorkPolicy, version: int, provider_rows: list[Any], gateway_url: str
) -> dict[str, Any]:
    routes = resolve_routes(policy, provider_rows)
    ids = [r["id"] for r in routes]
    default = policy.default_model if policy.default_model in ids else (ids[0] if ids else "")
    return {
        "version": version,
        "gateway": {"base_url": gateway_url, "models": [_public_route(r) for r in routes]},
        "default_model": default,
        "daily_token_quota": policy.daily_token_quota,
        "record_level": policy.record_level,
        "refresh_seconds": policy.refresh_seconds,
        "min_client_version": policy.min_client_version,
        "lock_model_settings": policy.lock_model_settings,
        "approval_tools": list(policy.approval_tools),
    }


def _public_route(r: dict[str, Any]) -> dict[str, Any]:
    """What a device sees: no upstream provider names or ids."""
    return {k: v for k, v in r.items() if k not in ("provider", "model")}


def version_tuple(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for p in v.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)
