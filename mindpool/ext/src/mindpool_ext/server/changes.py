"""What the admin request being handled changed, for the operation log.

:func:`note` and :func:`note_changes` are called where a change is saved;
outside an admin request (admin_log.py) they do nothing.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_MAX_VALUE = 300
_MAX_CHANGES = 50
_MAXPEOPLE = 100
# Long texts, titles drawn from people's work, webhook addresses, signing and app secrets,
# and uploaded organization files: only say that they changed.
_HIDDEN = {
    "notice_text",
    "robots",
    "title",
    "content",
    "notes",
    "app_secret",
    "people",
    "departments",
    "secret_key",
    "items",
}
# Values that are user ids; shown as names when the log is read.
PEOPLE = {"managers", "own_key_users", "successor_id", "system", "audit", "business"}
# Department ids, likewise.
GROUPS = {"group_ids"}

_changes: ContextVar[list[dict[str, Any]] | None] = ContextVar("mindpool_admin_changes")


def _short(field: str, value: Any) -> Any:
    if field.rsplit(".", 1)[-1] in _HIDDEN:
        return "…" if value else ""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if field.rsplit(".", 1)[-1] in PEOPLE | GROUPS and isinstance(value, (list, tuple)):
        return list(value)[:_MAXPEOPLE]
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if len(text) > _MAX_VALUE:
        return text[:_MAX_VALUE] + "…"
    return value


def note(field: str, after: Any, before: Any = None) -> None:
    """Add one changed field to the admin action being handled, if there is one."""
    found = _changes.get(None)
    if found is not None and len(found) < _MAX_CHANGES:
        found.append(
            {"field": field, "before": _short(field, before), "after": _short(field, after)}
        )


def note_changes(before: dict[str, Any], after: dict[str, Any], prefix: str = "") -> None:
    """Add every field that differs, looking into nested settings."""
    for key in after:
        old, new = before.get(key), after[key]
        if old == new:
            continue
        if isinstance(old, dict) and isinstance(new, dict):
            note_changes(old, new, f"{prefix}{key}.")
        else:
            note(prefix + key, new, old)


@contextmanager
def collected() -> Iterator[list[dict[str, Any]]]:
    """Collect what is noted inside the block, also by code run in other threads."""
    found: list[dict[str, Any]] = []
    token = _changes.set(found)
    try:
        yield found
    finally:
        _changes.reset(token)
