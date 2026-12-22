"""Content check of every model call at the gateway (DLP).

Three levels: ``block`` refuses the call, ``mask`` replaces what matched,
``remind`` lets it through and tells the employee. The admin keeps the rules.
No usable rules, or an error while checking, refuses the call: nothing goes to
a model unchecked while the check is on.

A call carries the whole conversation, so one hit comes back with every later
call. Events are kept once per conversation, rule and level.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

import regex
from pydantic import BaseModel, Field, field_validator, model_validator

from octop.infra.utils.ulid import new_ulid

from .store import now

logger = logging.getLogger(__name__)

SETTINGS_NAME = "dlp"
Level = Literal["block", "mask", "remind"]
Builtin = Literal["private_key", "secret", "password", "cn_id", "card", "mobile"]

# One pattern gets this long on one text. Longer means a pattern that blows up
# on this input; the call is refused instead of blocking the server.
PATTERN_SECONDS = 2.0
CONTEXT_CHARS = 30
# A reviewer lets one conversation past one rule for this long.
# Calls without a conversation (titles, memory notes) share one session per computer. They
# repeat what a conversation already said, so they are kept but not announced, and an
# approval would lift the rule for every later one.
BACKGROUND = "background-"
ALLOW_SECONDS = 7 * 86400

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_dlp_events (
        id            TEXT PRIMARY KEY,
        event_key     TEXT NOT NULL UNIQUE,
        ts            BIGINT NOT NULL,
        last_ts       BIGINT NOT NULL,
        user_id       BIGINT NOT NULL,
        device_id     TEXT NOT NULL,
        mode          TEXT NOT NULL,
        session_id    TEXT NOT NULL,
        project_alias TEXT NOT NULL DEFAULT '',
        rule_id       TEXT NOT NULL,
        rule_name     TEXT NOT NULL,
        level         TEXT NOT NULL,
        source        TEXT NOT NULL DEFAULT '',
        hits          BIGINT NOT NULL,
        context       TEXT NOT NULL DEFAULT '',
        status        TEXT NOT NULL DEFAULT 'open',
        appeal        TEXT NOT NULL DEFAULT '',
        appealed_at   BIGINT NOT NULL DEFAULT 0,
        decided_by    BIGINT NOT NULL DEFAULT 0,
        decided_at    BIGINT NOT NULL DEFAULT 0,
        note          TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_dlp_ts ON mindpool_dlp_events(last_ts)",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_dlp_user ON mindpool_dlp_events(user_id, last_ts)",
)


# ── Rules ────────────────────────────────────────────────────────────────────


class DlpRule(BaseModel):
    id: str = Field(default="", max_length=40, description="Kept when a rule is edited.")
    name: str = Field(min_length=1, max_length=40, description="What employees see on a hit.")
    level: Level
    kind: Literal["words", "regex", "builtin"] = "words"
    words: list[str] = Field(default_factory=list, max_length=2000)
    pattern: str = Field(default="", max_length=500)
    builtin: Builtin | None = None
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("规则要有名称")
        return v

    @field_validator("words")
    @classmethod
    def _words(cls, v: list[str]) -> list[str]:
        words = list(dict.fromkeys(w.strip() for w in v if w.strip()))
        if any(len(w) < 2 or len(w) > 100 for w in words):
            raise ValueError("每个词 2 到 100 个字符")
        return words

    @model_validator(mode="after")
    def _complete(self) -> DlpRule:
        if self.kind == "words" and not self.words:
            raise ValueError(f"规则“{self.name}”没有词语")
        if self.kind == "builtin" and self.builtin is None:
            raise ValueError(f"规则“{self.name}”没有选内置识别的内容")
        if self.kind == "regex":
            try:
                found = regex.compile(self.pattern).search("")
            except regex.error as exc:
                raise ValueError(f"规则“{self.name}”的正则表达式有错：{exc}") from exc
            if not self.pattern or found is not None:
                raise ValueError(f"规则“{self.name}”的正则表达式会匹配空内容")
        if not self.id:
            self.id = new_ulid()
        return self


class DlpSettings(BaseModel):
    enabled: bool = Field(default=True, description="Check calls before they reach a model.")
    rules: list[DlpRule] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _usable(self) -> DlpSettings:
        if self.enabled and not any(r.enabled for r in self.rules):
            raise ValueError("至少留一条启用的规则，或者关闭检查")
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError("两条规则的编号相同")
        if len({r.name for r in self.rules}) != len(self.rules):
            raise ValueError("两条规则的名称相同")
        return self


# A generic word list to start with, until the company has its own.
EXAMPLE_RULES = (
    DlpRule(
        id="ex-key-file", name="私钥文件", level="block", kind="builtin", builtin="private_key"
    ),
    DlpRule(
        id="ex-top-secret",
        name="密级标注",
        level="block",
        words=[
            "绝密★",
            "机密★",
            "秘密★",
            "密级：绝密",
            "密级：机密",
            "密级:绝密",
            "密级:机密",
            "核心商密",
        ],
    ),
    DlpRule(id="ex-secret", name="密钥和令牌", level="mask", kind="builtin", builtin="secret"),
    DlpRule(id="ex-password", name="密码", level="mask", kind="builtin", builtin="password"),
    DlpRule(id="ex-id", name="身份证号", level="mask", kind="builtin", builtin="cn_id"),
    DlpRule(id="ex-card", name="银行卡号", level="mask", kind="builtin", builtin="card"),
    DlpRule(id="ex-mobile", name="手机号", level="mask", kind="builtin", builtin="mobile"),
    DlpRule(
        id="ex-internal",
        name="内部资料标注",
        level="remind",
        words=["内部资料", "仅限内部", "禁止外传", "请勿外传", "注意保密", "商业秘密"],
    ),
    DlpRule(
        id="ex-pay",
        name="薪酬和未公开财务",
        level="remind",
        words=["工资表", "薪酬明细", "工资明细", "未公开财报", "裁员名单"],
    ),
)

# ``\b`` does not end a number next to Chinese text, so the edges are spelled out.
_LEFT, _RIGHT = r"(?<![A-Za-z0-9_.\-])", r"(?![A-Za-z0-9_])"
_BUILTIN: dict[str, tuple[str, ...]] = {
    "private_key": (r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*KEY-----|\Z)",),
    "secret": (
        rf"{_LEFT}(?:sk|rk|pk)-[A-Za-z0-9_\-]{{16,}}",
        rf"{_LEFT}(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{{20,}}",
        rf"{_LEFT}xox[abprs]-[A-Za-z0-9\-]{{10,}}",
        rf"{_LEFT}(?:AKIA|LTAI|AKID)[0-9A-Za-z]{{12,32}}{_RIGHT}",
        rf"{_LEFT}AIza[0-9A-Za-z_\-]{{30,}}",
        rf"{_LEFT}eyJ[A-Za-z0-9_\-]{{8,}}\.[A-Za-z0-9_\-]{{8,}}\.[A-Za-z0-9_\-]{{8,}}",
        r"(?i)\bbearer\s+(?=[A-Za-z0-9._\-]*\d)[A-Za-z0-9._\-]{20,}",
    ),
    # A value with letters and digits; code such as ``password = get_password()``
    # must reach the model unchanged.
    "password": (
        r"(?i)(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|密码|口令)[\"']?\s*(?:[:=：]|是|为)\s*"
        r"[\"']?\K(?=[^\s,;，；。'\"()\[\]{}<>]*\d)(?=[^\s,;，；。'\"()\[\]{}<>]*[A-Za-z])"
        r"[^\s,;，；。'\"()\[\]{}<>]{6,}(?![(\[])",
    ),
    "cn_id": (rf"{_LEFT}[1-9]\d{{16}}[\dXx]{_RIGHT}",),
    "card": (
        rf"{_LEFT}[3-6]\d{{3}}(?:[ \-]?\d{{4}}){{2}}(?:[ \-]?\d{{3,4}})(?:[ \-]?\d{{1,3}})?{_RIGHT}",
    ),
    "mobile": (rf"{_LEFT}(?:\+?86[ \-]?)?1[3-9]\d[ \-]?\d{{4}}[ \-]?\d{{4}}{_RIGHT}",),
}


def _is_cn_id(text: str) -> bool:
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    total = sum(int(d) * w for d, w in zip(text, weights, strict=False))
    return "10X98765432"[total % 11] == text[17].upper()


def _is_card(text: str) -> bool:
    from ..records_shape import luhn

    digits = re.sub(r"\D", "", text)
    return 15 <= len(digits) <= 19 and luhn(digits)


_CHECKS = {"cn_id": _is_cn_id, "card": _is_card}


class _Matcher:
    """One rule, compiled."""

    def __init__(self, rule: DlpRule) -> None:
        self.rule = rule
        if rule.kind == "words":
            # Longest first, and a Latin word only as a whole word.
            words = sorted(rule.words, key=len, reverse=True)
            sources: tuple[str, ...] = ("(?i)" + "|".join(self._word(w) for w in words),)
        elif rule.kind == "regex":
            sources = (rule.pattern,)
        else:
            sources = _BUILTIN[str(rule.builtin)]
        self.patterns = [regex.compile(s) for s in sources]
        self.check = _CHECKS.get(str(rule.builtin)) if rule.kind == "builtin" else None

    @staticmethod
    def _word(word: str) -> str:
        left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", word) else ""
        right = r"(?![A-Za-z0-9_])" if re.search(r"[A-Za-z0-9_]$", word) else ""
        # Not inside a placeholder, which a model may repeat.
        return f"(?<!已脱敏:){left}{re.escape(word)}{right}"

    def sub(self, text: str) -> tuple[str, int]:
        """``text`` with every match replaced, and how many there were."""
        count = 0

        def replace(m: Any) -> str:
            nonlocal count
            if not m.group(0) or (self.check is not None and not self.check(m.group(0))):
                return str(m.group(0))
            count += 1
            return self.placeholder

        for p in self.patterns:
            text = p.sub(replace, text, timeout=PATTERN_SECONDS, concurrent=True)
        return text, count

    @property
    def placeholder(self) -> str:
        # Often lands inside JSON, where a quote or backslash would break it.
        return f"[已脱敏:{re.sub(r'["\\]', '', self.rule.name)}]"


# ── Checking one call ────────────────────────────────────────────────────────


@dataclass
class Hit:
    rule: DlpRule
    count: int = 0
    source: str = ""
    context: str = ""


@dataclass
class Checked:
    body: Any
    hits: dict[str, Hit] = field(default_factory=dict)

    def at(self, level: str) -> list[Hit]:
        return [h for h in self.hits.values() if h.rule.level == level]


# File contents of a picture or an attachment: nothing in them reads as text.
_BINARY_KEYS = frozenset({"url", "data", "file_data"})
_BASE64 = re.compile(r"(?:data:[\w.+/;=\-]*;base64,)?[A-Za-z0-9+/_\-\r\n]+={0,2}\s*")
# Any number of backslashes: JSON inside JSON escapes them again, and the plain
# character is right at every depth.
_ESCAPED = re.compile(r"\\+u([0-9a-fA-F]{4})")


def _is_binary(key: str, text: str) -> bool:
    if key not in _BINARY_KEYS or not (text.startswith("data:") or len(text) > 200):
        return False
    return _BASE64.fullmatch(text) is not None


def _unescape(text: str) -> str:
    """Chinese written as ``\\u4e2d`` (JSON inside a text) in readable form."""

    def char(m: re.Match[str]) -> str:
        n = int(m.group(1), 16)
        return chr(n) if n >= 0xA0 and not 0xD800 <= n <= 0xDFFF else m.group(0)

    return _ESCAPED.sub(char, text) if "\\u" in text else text


class Checker:
    """The compiled rules; checks a call body without changing it."""

    def __init__(self, rules: list[DlpRule]) -> None:
        self.matchers = [_Matcher(r) for r in rules if r.enabled]

    def check(self, body: dict[str, Any], skip: frozenset[str] = frozenset()) -> Checked:
        """Look at every text of the call. Rules in ``skip`` do not apply."""
        out = Checked(body=None)
        matchers = [m for m in self.matchers if m.rule.id not in skip]
        result = {
            k: self._walk(v, k, "", out, matchers) for k, v in body.items() if k != "messages"
        }
        messages = body.get("messages")
        if isinstance(messages, list):
            result["messages"] = [
                self._walk(
                    m, "", str(m.get("role") or "") if isinstance(m, dict) else "", out, matchers
                )
                for m in messages
            ]
        elif messages is not None:
            result["messages"] = self._walk(messages, "", "", out, matchers)
        out.body = {k: result[k] for k in body}
        return out

    def _walk(self, value: Any, key: str, source: str, out: Checked, ms: list[_Matcher]) -> Any:
        if isinstance(value, str):
            return value if _is_binary(key, value) else self._text(value, source, out, ms)
        if isinstance(value, dict):
            return {k: self._walk(v, k, source, out, ms) for k, v in value.items()}
        if isinstance(value, list):
            return [self._walk(v, key, source, out, ms) for v in value]
        return value

    def _text(self, text: str, source: str, out: Checked, ms: list[_Matcher]) -> str:
        if len(text) < 2:
            return text
        readable = _unescape(text)
        sent, found = readable, []
        for m in ms:
            if m.rule.level == "mask":
                sent, n = m.sub(sent)
            else:
                _, n = m.sub(readable)
            if n:
                found.append((m, n))
        if not found:
            return text
        for m, n in found:
            hit = out.hits.setdefault(m.rule.id, Hit(m.rule))
            hit.count += n
            if not hit.context:
                hit.source = source
                hit.context = self._context(m, readable, ms)
        return sent if any(m.rule.level == "mask" for m, _ in found) else text

    @staticmethod
    def _context(matcher: _Matcher, text: str, ms: list[_Matcher]) -> str:
        """The words around the first match, with everything a pattern finds left out."""
        safe = text
        for m in ms:
            if m.rule.kind != "words":
                safe, _ = m.sub(safe)
        if matcher.rule.kind == "words":
            first = matcher.patterns[0].search(safe, timeout=PATTERN_SECONDS)
            span = first.span() if first is not None else None
        else:
            at = safe.find(matcher.placeholder)
            span = (at, at + len(matcher.placeholder)) if at >= 0 else None
        if span is None:
            return ""
        around = safe[max(0, span[0] - CONTEXT_CHARS) : span[1] + CONTEXT_CHARS]
        return " ".join(around.split())


class Unavailable(Exception):
    """The check is on but cannot run: the call must not go out."""


class Dlp:
    def __init__(self, rt: Any) -> None:
        self._rt = rt
        self._db = rt.server.services.db
        self._compiled: tuple[int, DlpSettings, Checker] | None = None

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    # settings
    def seed(self) -> bool:
        """Start with the example rules; returns whether this server had none."""
        body, _ = self._rt.store.get_policy(SETTINGS_NAME)
        if body:
            return False
        example = DlpSettings(rules=[r.model_copy() for r in EXAMPLE_RULES])
        self._rt.store.put_policy(example.model_dump(), 0, name=SETTINGS_NAME)
        return True

    def settings(self) -> tuple[DlpSettings, Checker]:
        """The saved rules, compiled once per saved version."""
        body, version = self._rt.store.get_policy(SETTINGS_NAME)
        if not body:
            raise Unavailable("no rules saved")
        if self._compiled is None or self._compiled[0] != version:
            s = DlpSettings.model_validate(body)
            self._compiled = (version, s, Checker(s.rules))
        return self._compiled[1], self._compiled[2]

    def public_settings(self) -> dict[str, Any]:
        try:
            s, _ = self.settings()
        except Exception as exc:
            return {"ready": False, "error": str(exc)[:300], "example": False, "settings": None}
        example = [r.model_dump() for r in s.rules] == [r.model_dump() for r in EXAMPLE_RULES]
        return {"ready": True, "error": "", "example": example, "settings": s.model_dump()}

    # checking
    def check_call(
        self, body: dict[str, Any], *, session_id: str = "", device_id: str = ""
    ) -> Checked | None:
        """Check a gateway call; ``None`` when the admin turned the check off."""
        try:
            s, checker = self.settings()
            if not s.enabled:
                return None
            return checker.check(body, self._allowed(device_id, session_id))
        except Exception as exc:
            logger.exception("mindpool dlp: could not check a call")
            raise Unavailable(str(exc)) from exc

    def clean_text(self, text: str) -> str:
        """For the server's own analysis calls: blocked passages go out as a note, the rest masked."""
        checked = self.check_call({"text": text})
        if checked is None:
            return text
        if checked.at("block"):
            return "（这条记录含有不能发给模型的内容，已略过）"
        return str(checked.body["text"])

    # events
    def _allowed(self, device_id: str, session_id: str) -> frozenset[str]:
        if not session_id or session_id.startswith(BACKGROUND):
            return frozenset()
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT rule_id FROM mindpool_dlp_events WHERE device_id = ? AND session_id = ? "
                "AND status = 'allowed' AND decided_at > ?",
                (device_id, session_id, now() - ALLOW_SECONDS),
            ).fetchall()
        return frozenset(str(dict(r)["rule_id"]) for r in rows)

    def record(self, checked: Checked, device: Any, session: dict[str, Any]) -> list[Hit]:
        """Save the hits; returns those this conversation did not have before."""
        # Personal mode: which rule and how often, never any content.
        keep_text = device.mode == "work" and self._rt.policy("work")[0].record_level != "metadata"
        t = now()
        fresh = []
        with self._db.transaction() as conn:
            for hit in checked.hits.values():
                sid = str(session.get("session_id") or "")
                key = f"{device.device_id}/{sid}/{hit.rule.id}/{hit.rule.level}"
                old = conn.execute(
                    "SELECT hits FROM mindpool_dlp_events WHERE event_key = ?", (key,)
                ).fetchone()
                news = old is None or int(dict(old)["hits"]) < hit.count
                if news and not sid.startswith(BACKGROUND):
                    fresh.append(hit)
                conn.execute(
                    "INSERT INTO mindpool_dlp_events(id, event_key, ts, last_ts, user_id, "
                    "device_id, mode, session_id, project_alias, rule_id, rule_name, level, "
                    "source, hits, context) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(event_key) DO UPDATE SET last_ts = excluded.last_ts, "
                    "hits = CASE WHEN excluded.hits > mindpool_dlp_events.hits "
                    "THEN excluded.hits ELSE mindpool_dlp_events.hits END",
                    (
                        new_ulid(),
                        key,
                        t,
                        t,
                        device.user_id,
                        device.device_id,
                        device.mode,
                        sid,
                        str(session.get("project_alias") or ""),
                        hit.rule.id,
                        hit.rule.name,
                        hit.rule.level,
                        hit.source,
                        hit.count,
                        hit.context if keep_text else "",
                    ),
                )
        return fresh

    def events(
        self,
        *,
        user_id: int | None = None,
        level: str = "",
        status: str = "",
        since: int = 0,
        until: int = 0,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        where, args = ["last_ts >= ?"], [since]
        for cond, value in (
            ("last_ts < ?", until),
            ("user_id = ?", user_id),
            ("level = ?", level),
            ("status = ?", status),
        ):
            if value:
                where.append(cond)
                args.append(value)  # type: ignore[arg-type]
        cond = " AND ".join(where)
        with self._db.connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS n FROM mindpool_dlp_events WHERE {cond}", args
            ).fetchone()
            waiting = conn.execute(
                "SELECT COUNT(*) AS n FROM mindpool_dlp_events WHERE status = 'appealed'"
            ).fetchone()
            rows = conn.execute(
                f"SELECT * FROM mindpool_dlp_events WHERE {cond} "
                "ORDER BY last_ts DESC, id DESC LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ).fetchall()
        out = [self._view(dict(r)) for r in rows]
        return {"total": int(dict(total)["n"]), "waiting": int(dict(waiting)["n"]), "rows": out}

    def _view(self, r: dict[str, Any]) -> dict[str, Any]:
        r.pop("event_key")
        r["background"] = str(r["session_id"]).startswith(BACKGROUND)
        r["user_label"] = self._rt.user_label(int(r["user_id"]))
        r["decided_by_label"] = self._rt.user_label(int(r["decided_by"])) if r["decided_by"] else ""
        return r

    def get(self, event_id: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM mindpool_dlp_events WHERE id = ?", (event_id,)
            ).fetchone()
        return self._view(dict(row)) if row else None

    def appeal(self, event_id: str, user_id: int, reason: str) -> bool:
        """The employee asks for a second look; once, before anyone decided."""
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE mindpool_dlp_events SET status = 'appealed', appeal = ?, appealed_at = ? "
                "WHERE id = ? AND user_id = ? AND status = 'open' AND level <> 'remind' "
                "AND session_id NOT LIKE ?",
                (reason, now(), event_id, user_id, f"{BACKGROUND}%"),
            )
        return int(cur.rowcount or 0) > 0

    def decide(self, event_id: str, reviewer: int, allow: bool, note: str) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE mindpool_dlp_events SET status = ?, decided_by = ?, decided_at = ?, "
                "note = ? WHERE id = ?",
                ("allowed" if allow else "upheld", reviewer, now(), note, event_id),
            )
        return int(cur.rowcount or 0) > 0

    def counts(self, since: int, until: int) -> dict[str, int]:
        """Events first seen in a period, by level, and how many were appealed."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT level, COUNT(*) AS n, SUM(CASE WHEN appealed_at > 0 THEN 1 ELSE 0 END) "
                "AS a FROM mindpool_dlp_events WHERE ts >= ? AND ts < ? AND mode = 'work' "
                "GROUP BY level",
                (since, until),
            ).fetchall()
        out = {"block": 0, "mask": 0, "remind": 0, "appeals": 0}
        for r in rows:
            d = dict(r)
            out[str(d["level"])] = int(d["n"])
            out["appeals"] += int(d["a"] or 0)
        return out

    def purge(self, older_than_days: int, mode: str) -> None:
        if older_than_days <= 0:
            return
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_dlp_events WHERE mode = ? AND last_ts < ?",
                (mode, now() - older_than_days * 86400),
            )


def refusal(hits: list[Hit]) -> str:
    names = "、".join(f"“{h.rule.name}”" for h in hits)
    return (
        f"内容没有发给模型：命中了公司的敏感内容规则{names}。"
        "请去掉相关内容，新建一个对话再试；如果是误拦，可以在公司服务器网页的“我的电脑”里申诉，"
        "通过后回到这个对话重新发送。"
    )


def notice_header(hits: list[Hit]) -> str:
    """Fresh hits for the employee's computer; ASCII, as headers must be."""
    return json.dumps(
        [{"level": h.rule.level, "rule": h.rule.name, "hits": h.count} for h in hits[:10]]
    )
