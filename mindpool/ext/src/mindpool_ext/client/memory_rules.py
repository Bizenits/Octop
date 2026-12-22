"""Long-term memory is only written after the employee confirms it.

Upstream turns every finished conversation into memories by itself, and the
model can save one at any time. On Mindpool computers, in both modes:

- what is extracted from a conversation waits under 记忆 → 待确认;
- the model's own ``memory_save`` waits for the employee's approval.

Memory itself never leaves the computer: it is kept in the expert's folder.
The model sees the parts used in a conversation, like the rest of that
conversation. Work records do not carry it (see records.py).
"""

from __future__ import annotations

import functools
from typing import Any

SAVE_TOOL = "memory_save"
MEMORY_TOOLS = frozenset({"memory_search", "memory_get", SAVE_TOOL})


def install_memory_confirmation() -> None:
    """Have extraction stop at candidates, which the memory page lists for review."""
    from octop_memory.service import MemoryService

    current = MemoryService.extract
    if getattr(current, "_mindpool", False):
        return

    @functools.wraps(current)
    def extract(self: Any, session_id: str, **kw: Any) -> dict[str, Any]:
        result: dict[str, Any] = current(self, session_id, **{**kw, "promote": False})
        return result

    extract._mindpool = True  # type: ignore[attr-defined]
    MemoryService.extract = extract  # type: ignore[method-assign]


def with_save_approval(hitl: dict[str, Any]) -> dict[str, Any]:
    """An approval setting that also asks before the model saves a memory."""
    tools = hitl.get("tools", "default")
    if not hitl.get("enabled"):
        tools = []
    elif tools == "default":
        from octop_harness.security.models import DEFAULT_HITL_TOOLS

        tools = list(DEFAULT_HITL_TOOLS)
    if SAVE_TOOL in tools:
        return hitl
    return {
        "allowed_decisions": ["approve", "reject"],
        **hitl,
        "enabled": True,
        "tools": [*tools, SAVE_TOOL],
    }


def ask_before_saving(server: Any) -> None:
    """Set the approval on an instance that has no company policy (yet)."""
    runtime = getattr(server, "app_runtime", None)
    if runtime is None:
        return
    registry = runtime.agent_registry
    policy = registry.security.load().to_dict()
    hitl = dict(policy.get("hitl") or {})
    wanted = with_save_approval(hitl)
    if wanted != hitl:
        policy["hitl"] = wanted
        registry.save_security(policy)
