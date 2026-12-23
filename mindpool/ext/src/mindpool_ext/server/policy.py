"""Policies: what an enrolled instance may use, and how it reports.

The admin edits a ``default`` policy for work mode and a ``personal`` policy
for personal mode. The bundle a device downloads is its mode's policy plus the
resolved model list and the gateway address.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from ..records_shape import RecordLevel

_CHECK_WORK = (
    "发给模型的内容会先经过公司的敏感内容检查：命中时可能被拦下、替换成占位符或只提醒你，"
    "并记下规则、次数和前后几十个字供安全审计员复核，你可以申诉。每月会随机抽查一部分工作记录。"
)
_CHECK_PERSONAL = (
    "发给公司模型的内容会先经过公司的敏感内容检查：命中时可能被拦下、替换成占位符或只提醒你，"
    "个人模式只记下命中的规则和次数，不记内容，你可以申诉。"
)

_WORK_2 = (
    "工作模式会把你的工作过程记录到公司服务器：每次向 AI 提的问题、AI 的回答和思考过程、"
    "用到的工具，以及 AI 新建或修改的文件内容。上传前会在本机去掉密钥、密码、证件号和银行卡号。"
    "这些记录用于公司知识积累、经验沉淀和工作能力评估的参考；管理员和你部门的主管可以查看，每次查看都会留痕。"
    "你本人可以随时查看自己的记录。"
)
_PERSONAL_1 = (
    "个人模式用公司账号连接公司服务器后，模型用量（时间、模型、用了多少）会上报公司，"
    "公司模型按你的个人额度计量；经公司允许自带密钥的模型，用量同样上报。个人模式的对话和文件留在你自己的电脑上；"
    "只有公司开启了个人模式过程回收时，才会按这里写明的范围上传，开启前会再请你确认。"
)

DEFAULT_NOTICE = _WORK_2 + _CHECK_WORK
DEFAULT_PERSONAL_NOTICE = _PERSONAL_1 + _CHECK_PERSONAL

# Default texts of earlier versions, saved as is by servers that kept them.
OLD_DEFAULT_NOTICES = (
    "工作模式会把你的工作过程记录到公司服务器：每次向 AI 提的问题、AI 的回答和思考过程、"
    "用到的工具，以及 AI 新建或修改的文件内容。上传前会在本机去掉密钥、密码、证件号和银行卡号。"
    "这些记录用于公司知识积累、经验沉淀和工作能力评估的参考，你本人可以随时查看自己的记录。",
    _WORK_2,
)


def with_check_notice(text: str, mode: str) -> str:
    """A saved notice with the content check in it; the company's own wording stays."""
    if mode == "personal":
        default, extra = DEFAULT_PERSONAL_NOTICE, _CHECK_PERSONAL
    else:
        default, extra = DEFAULT_NOTICE, _CHECK_WORK
    if text in (_PERSONAL_1, *OLD_DEFAULT_NOTICES):
        return default
    if extra in text:
        return text
    # The policy keeps at most 4000 characters.
    return f"{text[: 4000 - len(extra) - 1]}\n{extra}" if text else default


# Fields copied from a server model entry into the bundle, so the work instance
# shows the same context window and capabilities.
_MODEL_META = ("name", "context_window", "max_tokens", "max_input_tokens", "input", "reasoning")


class Fallback(BaseModel):
    provider: str = Field(description="Server provider name.")
    model: str = Field(description="Model id at that provider.")


class ModelRoute(BaseModel):
    id: str = Field(description="Model id the work instance sees.")
    provider: str = Field(description="Server provider name that holds the key.")
    model: str = Field(description="Model id at that provider.")
    name: str | None = Field(default=None, description="Display name.")
    fallbacks: list[Fallback] = Field(
        default_factory=list,
        max_length=3,
        description="Tried in order when this channel cannot be reached or is overloaded.",
    )


AUTO_MODEL = "auto"


class AutoModel(BaseModel):
    """The "auto" model: picks a real one per call from its images and length."""

    enabled: bool = False
    text_model: str = Field(default="", max_length=200, description="Model id for ordinary calls.")
    vision_model: str = Field(default="", max_length=200, description="When a message has images.")
    long_model: str = Field(default="", max_length=200, description="When the call is long.")
    long_chars: int = Field(
        default=60_000, ge=1_000, le=10_000_000, description="Characters that count as long."
    )


class CommandRule(BaseModel):
    pattern: str = Field(min_length=1, max_length=500, description="Regular expression.")
    description: str = Field(default="", max_length=200)

    @field_validator("pattern")
    @classmethod
    def _valid(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as exc:
            raise ValueError(f"bad command rule {v!r}: {exc}") from exc
        return v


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
    calls_per_minute: int = Field(
        default=0,
        ge=0,
        le=10000,
        description="Model calls one person may make per minute, across all server instances; 0: no limit.",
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
    watermark: bool = Field(
        default=True,
        description="Work mode: the person's name and the date, faint, across the pages, so a "
        "screenshot shows whose it is.",
    )
    banner: bool = Field(default=True, description="Work mode: a strip at the top of every page.")
    live_view: bool = Field(
        default=True,
        description="Work mode: employees may turn on watching their running conversations on "
        "the company web page (each employee decides on their own computer; off there by default).",
    )
    banner_text: str = Field(
        default="", max_length=200, description="Text of the strip; empty for the built-in one."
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
    auto_model: AutoModel = Field(default_factory=AutoModel)
    connector_access: Literal["all", "listed"] = Field(
        default="all", description="Which connectors work mode may use: all, or ``connectors``."
    )
    connectors: list[str] = Field(
        default_factory=list, max_length=200, description="Allowed connector kinds when listed."
    )
    command_guard: Literal["warn", "require_approval", "block"] = Field(
        default="warn",
        description="What happens to a dangerous command in work mode: only logged, "
        "waits for the employee, or refused.",
    )
    command_rules: list[CommandRule] = Field(
        default_factory=list,
        max_length=100,
        description="Company rules added to the built-in dangerous-command rules.",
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


class PersonalPolicy(WorkPolicy):
    """Personal mode connected with a company account.

    Company models only, through the gateway and a separate quota, unless the
    admin lets everyone or named people add their own model keys. Usage is
    reported either way; work records only when ``upload_records`` is on.
    """

    record_level: RecordLevel = Field(
        default="summary", description="What each record keeps when records are uploaded."
    )
    upload_records: bool = Field(
        default=False, description="Upload personal-mode records (usage is always reported)."
    )
    notice_text: str = Field(
        default=DEFAULT_PERSONAL_NOTICE,
        max_length=4000,
        description="What employees confirm before personal mode is used.",
    )
    approval_tools: list[str] = Field(
        default_factory=list,
        description="Tools that wait for the employee's approval on every call.",
    )
    allow_own_keys: bool = Field(
        default=False, description="Everyone may add their own model keys in personal mode."
    )
    own_key_users: list[int] = Field(
        default_factory=list,
        max_length=1000,
        description="People who may add their own model keys in personal mode.",
    )

    def own_keys_for(self, user_id: int) -> bool:
        return self.allow_own_keys or user_id in self.own_key_users


def _is_openai_protocol(kind: str) -> bool:
    from octop.infra.agents.providers.store import KIND_TO_PROTOCOL

    # Azure speaks the same protocol at its own addresses (see upstream.py).
    return bool(KIND_TO_PROTOCOL.get(kind, kind) == "openai")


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
            fallbacks = [
                {"provider": f.provider, "model": f.model}
                for f in r.fallbacks
                if (f.provider, f.model) in by_key
            ]
            if fallbacks:
                entry["fallbacks"] = fallbacks
            if r.name:
                entry["name"] = r.name
            routes.append(entry)
        return _with_auto(policy, routes)
    counts: dict[str, int] = {}
    for m in available:
        counts[m["model"]] = counts.get(m["model"], 0) + 1
    for m in available:
        mid = m["model"] if counts[m["model"]] == 1 else f"{m['provider_name']}:{m['model']}"
        auto: dict[str, Any] = {"id": mid, "provider": m["provider_name"], "model": m["model"]}
        auto.update({k: m.get(k) for k in _MODEL_META if m.get(k) is not None})
        routes.append(auto)
    return _with_auto(policy, routes)


def _with_auto(policy: WorkPolicy, routes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Put the "auto" entry first when it is on and has something to pick from."""
    auto = policy.auto_model
    by_id = {r["id"]: r for r in routes}
    if not auto.enabled or not routes or AUTO_MODEL in by_id:
        return routes
    text = by_id.get(auto.text_model) or routes[0]
    vision = by_id.get(auto.vision_model) or text
    long = by_id.get(auto.long_model) or text
    entry: dict[str, Any] = {
        "id": AUTO_MODEL,
        "provider": "",
        "model": "",
        "name": "自动选择",
        "auto": {
            "text": text["id"],
            "vision": vision["id"],
            "long": long["id"],
            "long_chars": auto.long_chars,
        },
    }
    if vision.get("input") is not None:
        entry["input"] = vision["input"]
    if long.get("context_window") is not None:
        entry["context_window"] = long["context_window"]
    return [entry, *routes]


def _content_size(content: Any) -> tuple[int, bool]:
    """``(text characters, has images)`` of one message's content."""
    if isinstance(content, str):
        return len(content), False
    size, image = 0, False
    for part in content if isinstance(content, list) else []:
        if not isinstance(part, dict):
            continue
        if "image" in str(part.get("type") or ""):
            image = True
        else:
            size += len(str(part.get("text") or ""))
    return size, image


def pick_auto(route: dict[str, Any], body: dict[str, Any]) -> str:
    """The model id the "auto" entry stands for in this call."""
    size, image = 0, False
    for m in body.get("messages") or []:
        if isinstance(m, dict):
            n, has = _content_size(m.get("content"))
            size += n
            image = image or has
    auto = route["auto"]
    if image:
        return str(auto["vision"])
    return str(auto["long"] if size >= int(auto["long_chars"]) else auto["text"])


def build_bundle(
    policy: WorkPolicy,
    version: int,
    provider_rows: list[Any],
    gateway_url: str,
    user_id: int = 0,
    company_knowledge: bool = False,
) -> dict[str, Any]:
    routes = resolve_routes(policy, provider_rows)
    ids = [r["id"] for r in routes]
    default = policy.default_model if policy.default_model in ids else (ids[0] if ids else "")
    bundle = {
        "version": version,
        "gateway": {"base_url": gateway_url, "models": [_public_route(r) for r in routes]},
        "default_model": default,
        "daily_token_quota": policy.daily_token_quota,
        "calls_per_minute": policy.calls_per_minute,
        "record_level": policy.record_level,
        "redact_patterns": list(policy.redact_patterns),
        "notice": {"version": policy.notice_version, "text": policy.notice_text},
        "refresh_seconds": policy.refresh_seconds,
        "min_client_version": policy.min_client_version,
        "lock_model_settings": policy.lock_model_settings,
        "approval_tools": list(policy.approval_tools),
        **_mode_fields(policy, user_id),
    }
    if bundle["mode"] == "work":
        bundle["company_knowledge"] = company_knowledge
    # Changes when anything in the bundle does, also when the person's
    # department (and not the company policy's version) changed.
    raw = json.dumps(bundle, sort_keys=True, ensure_ascii=False)
    bundle["revision"] = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return bundle


def _mode_fields(policy: WorkPolicy, user_id: int) -> dict[str, Any]:
    if not isinstance(policy, PersonalPolicy):
        return {
            "mode": "work",
            "upload_records": True,
            "own_keys": False,
            # null: every connector.
            "connectors": list(policy.connectors) if policy.connector_access == "listed" else None,
            "command_guard": policy.command_guard,
            "command_rules": [r.model_dump() for r in policy.command_rules],
            "watermark": policy.watermark,
            "banner": policy.banner,
            "banner_text": policy.banner_text,
            "live_view": policy.live_view,
        }
    own = policy.own_keys_for(user_id)
    return {
        "mode": "personal",
        "upload_records": policy.upload_records,
        "own_keys": own,
        # Company models only, unless this person may bring their own keys.
        "lock_model_settings": not own,
    }


def _public_route(r: dict[str, Any]) -> dict[str, Any]:
    """What a device sees: no upstream provider names or ids."""
    return {k: v for k, v in r.items() if k not in ("provider", "model", "auto", "fallbacks")}


def version_tuple(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for p in v.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def connector_kinds() -> list[dict[str, str]]:
    """Connector kinds an allow list can name, custom MCP servers included."""
    from octop.infra.connectors.catalog import list_catalog

    out = [{"kind": e.kind, "label": str(e.name.resolve("zh")) or e.kind} for e in list_catalog()]
    if not any(k["kind"] == "custom-mcp" for k in out):
        out.append({"kind": "custom-mcp", "label": "自定义 MCP"})
    return out
