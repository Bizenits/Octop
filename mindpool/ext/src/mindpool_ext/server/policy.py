"""Work policy: what an enrolled work instance may use, and how it reports.

The admin edits one ``default`` policy. The bundle a device downloads is the
policy plus the resolved model list and the gateway address.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

from ..records_shape import RecordLevel

DEFAULT_NOTICE = (
    "工作模式会把你的工作过程记录到公司服务器：每次向 AI 提的问题、AI 的回答和思考过程、"
    "用到的工具，以及 AI 新建或修改的文件内容。上传前会在本机去掉密钥、密码、证件号和银行卡号。"
    "这些记录用于公司知识积累、经验沉淀和工作能力评估的参考，你本人可以随时查看自己的记录。"
)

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
        default="full",
        description=(
            "What each work record keeps. metadata: who, when, model, tokens. "
            "summary: also the title, the start of the question and answer, tool and "
            "file names. full: the whole turn, including file contents."
        ),
    )
    retention_days: int = Field(
        default=365, ge=0, le=3650, description="Delete work records older than this; 0 = keep."
    )
    redact_patterns: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Extra regular expressions the device masks before upload.",
    )
    notice_version: int = Field(
        default=1, ge=1, description="Raise to ask every employee to read the notice again."
    )
    notice_text: str = Field(
        default=DEFAULT_NOTICE, max_length=4000, description="What employees confirm before use."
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

    @field_validator("redact_patterns")
    @classmethod
    def _valid_patterns(cls, v: list[str]) -> list[str]:
        out = []
        for p in v:
            p = p.strip()
            if not p:
                continue
            if len(p) > 500:
                raise ValueError("a redaction pattern is longer than 500 characters")
            try:
                re.compile(p)
            except re.error as exc:
                raise ValueError(f"bad redaction pattern {p!r}: {exc}") from exc
            out.append(p)
        return out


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
        "redact_patterns": list(policy.redact_patterns),
        "notice": {"version": policy.notice_version, "text": policy.notice_text},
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
