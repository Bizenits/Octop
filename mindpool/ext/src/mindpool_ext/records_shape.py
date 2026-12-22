"""Work records: one per AI turn in work mode, shaped by the company's record level.

Shared by the work instance (which builds and redacts records) and the server
(which shapes again on arrival, so a device cannot send more than the policy
allows).

Record fields (all optional except ``record_id`` and ``ts``)::

    record_id, ts, thread_id, title,
    project: {alias, name},
    question, answer, reasoning,
    tools: [{name, status, args, result}],
    files: [{path, op, size, kind, content | diff}],
    model, input_tokens, output_tokens, duration_ms,
    outcome: ok | error | reverted,
    redactions: number of values replaced by the redactor
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, Literal

RecordLevel = Literal["metadata", "summary", "full"]
LEVELS: tuple[RecordLevel, ...] = ("metadata", "summary", "full")

# Caps for the full level. Long values are cut, never dropped silently: a cut
# value ends with a marker so a reader knows there was more.
FULL_TEXT_CAP = 20_000
TOOL_FIELD_CAP = 2_000
FILE_CONTENT_CAP = 64_000
MAX_FILES = 50
MAX_TOOLS = 100
SUMMARY_QUESTION_CAP = 300
SUMMARY_ANSWER_CAP = 800

_CUT = "…[截断]"

_META_FIELDS = (
    "record_id",
    "ts",
    "thread_id",
    "model",
    "input_tokens",
    "output_tokens",
    "duration_ms",
    "outcome",
    "redactions",
)


def cut(text: Any, cap: int) -> str:
    s = "" if text is None else str(text)
    return s if len(s) <= cap else s[:cap] + _CUT


def shape_record(rec: dict[str, Any], level: str) -> dict[str, Any]:
    """Keep only what ``level`` allows, with size caps."""
    lvl = level if level in LEVELS else "metadata"
    out: dict[str, Any] = {k: rec[k] for k in _META_FIELDS if k in rec}
    out["level"] = lvl
    project = rec.get("project") or {}
    out["project"] = {"alias": str(project.get("alias", ""))[:40]}
    tools = list(rec.get("tools") or [])[:MAX_TOOLS]
    files = list(rec.get("files") or [])[:MAX_FILES]
    out["tool_count"] = len(rec.get("tools") or [])
    out["file_count"] = len(rec.get("files") or [])
    if lvl == "metadata":
        return out
    out["project"]["name"] = str(project.get("name", ""))[:200]
    out["title"] = cut(rec.get("title"), 200)
    if lvl == "summary":
        out["question"] = cut(rec.get("question"), SUMMARY_QUESTION_CAP)
        out["answer"] = cut(rec.get("answer"), SUMMARY_ANSWER_CAP)
        out["tools"] = [
            {"name": str(t.get("name", "")), "status": str(t.get("status", ""))} for t in tools
        ]
        out["files"] = [{k: f[k] for k in ("path", "op", "size", "kind") if k in f} for f in files]
        return out
    out["question"] = cut(rec.get("question"), FULL_TEXT_CAP)
    out["answer"] = cut(rec.get("answer"), FULL_TEXT_CAP)
    out["reasoning"] = cut(rec.get("reasoning"), FULL_TEXT_CAP)
    out["tools"] = [
        {
            "name": str(t.get("name", "")),
            "status": str(t.get("status", "")),
            "args": cut(t.get("args"), TOOL_FIELD_CAP),
            "result": cut(t.get("result"), TOOL_FIELD_CAP),
        }
        for t in tools
    ]
    shaped_files = []
    for f in files:
        g = {k: f[k] for k in ("path", "op", "size", "kind") if k in f}
        for k in ("content", "diff"):
            if f.get(k):
                g[k] = cut(f[k], FILE_CONTENT_CAP)
        shaped_files.append(g)
    out["files"] = shaped_files
    return out


# ── Redaction ────────────────────────────────────────────────────────────────

_BUILTIN_PATTERNS: tuple[tuple[str, str], ...] = (
    ("private_key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ("api_key", r"\b(?:sk|rk|pk)-[A-Za-z0-9_\-]{16,}"),
    ("api_key", r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"),
    ("api_key", r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    ("api_key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("api_key", r"\bAIza[0-9A-Za-z_\-]{30,}"),
    ("token", r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    ("token", r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}"),
    (
        "password",
        r"(?i)((?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token|密码|口令)"
        r"\s*[:=：]\s*)([^\s,;'\"]{4,})",
    ),
    ("cn_id", r"(?<!\d)\d{17}[\dXx](?!\d)"),
)
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


class Redactor:
    """Replace secrets and identity numbers with ``[已脱敏:kind]`` before upload."""

    def __init__(self, extra_patterns: Iterable[str] = ()) -> None:
        self._patterns: list[tuple[str, re.Pattern[str]]] = [
            (kind, re.compile(p)) for kind, p in _BUILTIN_PATTERNS
        ]
        for p in extra_patterns:
            try:
                self._patterns.append(("custom", re.compile(p)))
            except re.error:
                continue  # a bad company pattern must not stop uploads
        self.count = 0

    def text(self, value: Any) -> Any:
        if not isinstance(value, str) or not value:
            return value
        out = value
        for kind, pat in self._patterns:
            if kind == "password":
                out, n = pat.subn(lambda m: f"{m.group(1)}[已脱敏:password]", out)
            else:
                out, n = pat.subn(f"[已脱敏:{kind}]", out)
            self.count += n

        def card(m: re.Match[str]) -> str:
            digits = re.sub(r"\D", "", m.group(0))
            if 13 <= len(digits) <= 19 and _luhn(digits):
                self.count += 1
                return "[已脱敏:card]"
            return m.group(0)

        return _CARD.sub(card, out)

    def record(self, rec: dict[str, Any]) -> dict[str, Any]:
        """Redact every free-text field of a record in place; returns it."""
        for k in ("title", "question", "answer", "reasoning"):
            if k in rec:
                rec[k] = self.text(rec[k])
        for t in rec.get("tools") or []:
            for k in ("args", "result"):
                if k in t:
                    t[k] = self.text(t[k])
        for f in rec.get("files") or []:
            for k in ("content", "diff"):
                if k in f:
                    f[k] = self.text(f[k])
        rec["redactions"] = int(rec.get("redactions") or 0) + self.count
        self.count = 0
        return rec
