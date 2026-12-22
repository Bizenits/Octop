"""Digital twins: how one employee works, as an expert the AI can reuse.

Built only from the person's own work-mode records, when they ask for it. The
company owns it; the person sees and edits every item. Items of kind ``habit``
are personal: they stay with their owner and are left out when a twin is
shared or handed over. When someone leaves, an admin freezes the twin and
gives it to a successor.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Literal

from pydantic import BaseModel, Field

from octop.infra.utils.ulid import new_ulid

from ..catalog import content_hash
from . import blobstore
from .analysis import batches, call_model, parse_reply, record_text
from .store import now

logger = logging.getLogger(__name__)

SETTINGS_NAME = "twins"
Kind = Literal["habit", "practice", "prompt", "template"]
KIND_LABELS: dict[str, str] = {
    "habit": "个人习惯",
    "practice": "做事方法",
    "prompt": "常用提问方式",
    "template": "模板",
}
MAX_ITEMS = 200
MAX_RECORDS = 100
REFRESH_GAP = 600
REF_PREFIX = "twin-"

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_twins (
        user_id        BIGINT PRIMARY KEY,
        name           TEXT NOT NULL,
        status         TEXT NOT NULL DEFAULT 'active',
        on_my_computer INTEGER NOT NULL DEFAULT 1,
        share          TEXT NOT NULL DEFAULT 'private',
        request_items  TEXT NOT NULL DEFAULT '[]',
        shared_items   TEXT NOT NULL DEFAULT '[]',
        shared_groups  TEXT NOT NULL DEFAULT '[]',
        successor_id   BIGINT NOT NULL DEFAULT 0,
        read_until     BIGINT NOT NULL DEFAULT 0,
        refreshed_at   BIGINT NOT NULL DEFAULT 0,
        tokens         BIGINT NOT NULL DEFAULT 0,
        error          TEXT NOT NULL DEFAULT '',
        created_at     BIGINT NOT NULL,
        updated_at     BIGINT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_twin_items (
        id         TEXT PRIMARY KEY,
        user_id    BIGINT NOT NULL,
        kind       TEXT NOT NULL,
        title      TEXT NOT NULL,
        content    TEXT NOT NULL,
        enabled    INTEGER NOT NULL DEFAULT 1,
        created_at BIGINT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_twin_items ON mindpool_twin_items(user_id)",
    # Records the person chose to keep out of their twin.
    """CREATE TABLE IF NOT EXISTS mindpool_twin_skips (
        user_id   BIGINT NOT NULL,
        record_id TEXT NOT NULL,
        ts        BIGINT NOT NULL,
        PRIMARY KEY (user_id, record_id)
    )""",
)

SYSTEM_PROMPT = """MINDPOOL_TWIN
你在帮一位员工整理“我是怎么做事的”，让 AI 以后能照着他的做法干活。下面是他在工作模式里和 AI 一起完成的若干轮工作，每轮以 [#编号] 开头。

只提炼反复出现、或他明确要求过的做法，不要复述某一次工作的内容。每条写成 AI 可以直接照做的指令。分四类：
- habit：个人习惯和偏好，例如语气、称呼、排版喜好
- practice：做事方法，例如步骤、检查点、判断标准
- prompt：常用的提问方式，写成可以直接复制的提示词
- template：常用文档的模板

不要写入：密钥、密码、客户或同事的个人信息、对任何人的评价、健康或家庭等私人情况。
已有条目会列在开头，不要重复它们。没有值得提炼的就返回空列表。

只输出一个 JSON 对象：{"items": [{"kind": "practice", "title": "不超过 30 字", "content": "具体内容"}]}"""


class TwinError(Exception):
    """A refusal to show to the person; the message is for them."""


class TwinSettings(BaseModel):
    enabled: bool = Field(default=False, description="Employees can build their own twin.")
    min_score: int = Field(
        default=0,
        ge=0,
        le=5,
        description="Only read turns the analysis scored at least this; 0 = every turn. "
        "When there are more than fit, the best scored come first either way.",
    )


class TwinItem(BaseModel):
    kind: Kind
    title: str = Field(min_length=1, max_length=80)
    content: str = Field(min_length=1, max_length=8000)


def clean_items(data: dict[str, Any], known_titles: set[str]) -> list[TwinItem]:
    """The valid new items in a model reply."""
    out = []
    raw = data.get("items")
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict) or r.get("kind") not in KIND_LABELS:
            continue
        title = " ".join(str(r.get("title") or "").split())[:80]
        content = str(r.get("content") or "").strip()[:8000]
        if not title or not content or title in known_titles:
            continue
        known_titles.add(title)
        out.append(TwinItem(kind=r["kind"], title=title, content=content))
    return out


def shareable(items: list[dict[str, Any]]) -> list[dict[str, str]]:
    """What may leave the owner: switched-on items without personal habits."""
    return [
        {"kind": i["kind"], "title": i["title"], "content": i["content"]}
        for i in items
        if i["kind"] != "habit" and i.get("enabled", True)
    ]


def twin_expert(
    ref_id: str, name: str, description: str, items: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    """A twin as an expert snapshot (see ../catalog.py for the format)."""
    parts = [
        f"# {name}",
        "你按下面这套做法干活。它来自公司同事在工作中的积累；和用户当下的要求冲突时，以用户的要求为准。",
    ]
    for kind, label in KIND_LABELS.items():
        mine = [i for i in items if i["kind"] == kind]
        if mine:
            parts.append(f"## {label}")
            parts += [f"### {i['title']}\n\n{i['content']}" for i in mine]
    manifest = {"id": ref_id, "label_zh": name, "label_en": name, "prompt_files": ["AGENTS.md"]}
    meta = {
        "name": name,
        "description": description,
        "slug": ref_id,
        "icon_name": "",
        "color": "",
    }
    files = [
        ("AGENTS.md", ("\n\n".join(parts) + "\n").encode()),
        ("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode()),
    ]
    return meta, files


class Twins:
    def __init__(self, rt: Any) -> None:
        self._rt = rt
        self._db = rt.server.services.db
        self._running: set[int] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def settings(self) -> TwinSettings:
        body, _ = self._rt.store.get_policy(SETTINGS_NAME)
        return TwinSettings.model_validate(body) if body else TwinSettings()

    def save_settings(self, s: TwinSettings, user_id: int) -> None:
        self._rt.store.put_policy(s.model_dump(), user_id, name=SETTINGS_NAME)

    # ── reading ───────────────────────────────────────────────────────────

    def get(self, user_id: int) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_twins WHERE user_id = ?", (user_id,)
            ).fetchone()
        return self._row(r) if r else None

    def all(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM mindpool_twins ORDER BY created_at").fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        row = dict(r)
        for k in ("request_items", "shared_items", "shared_groups"):
            row[k] = json.loads(row[k] or "[]")
        row["on_my_computer"] = bool(row["on_my_computer"])
        return row

    def items(self, user_id: int) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mindpool_twin_items WHERE user_id = ? ORDER BY kind, created_at, id",
                (user_id,),
            ).fetchall()
        return [{**dict(r), "enabled": bool(dict(r)["enabled"])} for r in rows]

    def running(self, user_id: int) -> bool:
        return user_id in self._running

    # ── the owner's changes ───────────────────────────────────────────────

    def _editable(self, user_id: int) -> dict[str, Any]:
        twin = self.get(user_id)
        if twin is None:
            raise TwinError("你还没有数字分身")
        if twin["status"] != "active":
            raise TwinError("这个分身已冻结，不能再修改")
        return twin

    def _set(self, user_id: int, **fields: Any) -> None:
        fields["updated_at"] = now()
        for k in ("request_items", "shared_items", "shared_groups"):
            if k in fields:
                fields[k] = json.dumps(fields[k], ensure_ascii=False)
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE mindpool_twins SET {sets} WHERE user_id = ?", (*fields.values(), user_id)
            )

    def update(self, user_id: int, **fields: Any) -> None:
        self._editable(user_id)
        if "on_my_computer" in fields:
            fields["on_my_computer"] = int(fields["on_my_computer"])
        if fields:
            self._set(user_id, **fields)

    def add_item(self, user_id: int, item: TwinItem) -> None:
        self._editable(user_id)
        self._insert(user_id, [item])

    def _insert(self, user_id: int, items: list[TwinItem]) -> None:
        if self.get(user_id) is None:
            raise TwinError("这个分身已被删除")
        room = MAX_ITEMS - len(self.items(user_id))
        if items and room <= 0:
            raise TwinError(f"最多 {MAX_ITEMS} 条，先删掉一些")
        with self._db.transaction() as conn:
            for i in items[:room]:
                conn.execute(
                    "INSERT INTO mindpool_twin_items(id, user_id, kind, title, content, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (new_ulid(), user_id, i.kind, i.title, i.content, now()),
                )

    def update_item(self, user_id: int, item_id: str, **fields: Any) -> bool:
        self._editable(user_id)
        if not fields:
            return False
        if "enabled" in fields:
            fields["enabled"] = int(fields["enabled"])
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE mindpool_twin_items SET {sets} WHERE id = ? AND user_id = ?",
                (*fields.values(), item_id, user_id),
            )
            return bool(getattr(cur, "rowcount", 0))

    def delete_item(self, user_id: int, item_id: str) -> bool:
        self._editable(user_id)
        with self._db.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM mindpool_twin_items WHERE id = ? AND user_id = ?", (item_id, user_id)
            )
            return bool(getattr(cur, "rowcount", 0))

    def delete(self, user_id: int) -> None:
        self._editable(user_id)
        if self.running(user_id):
            raise TwinError("正在整理，等它结束再删除")
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM mindpool_twin_items WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM mindpool_twin_skips WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM mindpool_twins WHERE user_id = ?", (user_id,))

    # ── building from work records ────────────────────────────────────────

    def _model(self) -> tuple[Any, str]:
        s = self._rt.analyzer.settings()
        provider = next((p for p in self._rt.provider_rows() if p.name == s.provider), None)
        if not s.model or provider is None or not provider.api_key:
            raise TwinError("公司还没有选择用于整理的模型，请联系管理员")
        return provider, s.model

    def model_ready(self) -> bool:
        try:
            self._model()
        except TwinError:
            return False
        return True

    def candidates(self, user_id: int, since: int) -> list[dict[str, Any]]:
        """The person's work-mode turns after ``since`` with their score and whether the
        next refresh reads them, best first."""
        rows = self._rt.analyzer.store.records_for(user_id, since + 1, "work")
        scores = {
            a["record_id"]: a for a in self._rt.analyzer.store.assessments_for(user_id, since + 1)
        }
        skipped = self.skipped(user_id)
        least = self.settings().min_score
        out = []
        for r in rows:
            body = blobstore.body_of(r.get("body"))
            if not body.get("question") or r.get("outcome") == "reverted":
                continue
            a = scores.get(r["id"]) or {}
            score = int(a.get("score") or 0)
            out.append(
                {
                    **body,
                    "record_id": r["id"],
                    "ts": int(r["ts"]),
                    "score": score,
                    "task_type": a.get("task_type") or "",
                    "skipped": r["id"] in skipped,
                    "eligible": not least or score >= least,
                }
            )
        out.sort(key=lambda c: (-c["score"], -c["ts"]))
        return out

    def _unread(self, user_id: int, since: int) -> list[dict[str, Any]]:
        """What the next refresh reads: chosen, eligible turns, best first up to the limit,
        then oldest first."""
        picked = [c for c in self.candidates(user_id, since) if c["eligible"] and not c["skipped"]][
            :MAX_RECORDS
        ]
        picked.sort(key=lambda c: c["ts"])
        return picked

    def skipped(self, user_id: int) -> set[str]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT record_id FROM mindpool_twin_skips WHERE user_id = ?", (user_id,)
            ).fetchall()
        return {str(dict(r)["record_id"]) for r in rows}

    def choose(self, user_id: int, record_id: str, use: bool) -> None:
        """Keep one of the person's own turns out of their twin, or let it in again."""
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mindpool_twin_skips WHERE user_id = ? AND record_id = ?",
                (user_id, record_id),
            )
            if not use:
                conn.execute(
                    "INSERT INTO mindpool_twin_skips(user_id, record_id, ts) VALUES (?, ?, ?)",
                    (user_id, record_id, now()),
                )

    def unread_count(self, user_id: int) -> int:
        twin = self.get(user_id)
        return len(self._unread(user_id, twin["read_until"] if twin else 0))

    def start_refresh(self, user_id: int) -> None:
        """Read the person's new records in the background; creates the twin the first time."""
        if not self.settings().enabled:
            raise TwinError("公司没有开放数字分身")
        if user_id in self._running:
            raise TwinError("正在整理，请稍等")
        self._model()
        twin = self.get(user_id)
        if twin is None:
            t = now()
            with self._db.transaction() as conn:
                conn.execute(
                    "INSERT INTO mindpool_twins(user_id, name, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (user_id, f"{self._rt.user_label(user_id)}的分身", t, t),
                )
        else:
            self._editable(user_id)
            if not twin["error"] and now() - twin["refreshed_at"] < REFRESH_GAP:
                raise TwinError("刚整理过，过 10 分钟再试")
        self._running.add(user_id)
        task = asyncio.create_task(self._refresh(user_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _refresh(self, user_id: int) -> None:
        tokens = 0
        error = ""
        try:
            twin = self.get(user_id)
            assert twin is not None
            tokens = twin["tokens"]
            provider, model = self._model()
            records = self._unread(user_id, twin["read_until"])[:MAX_RECORDS]
            for batch in batches(records):
                titles = [i["title"] for i in self.items(user_id)]
                text = "已有条目：" + ("；".join(titles) or "无") + "\n\n"
                text += "\n\n".join(
                    self._rt.dlp.clean_text(record_text(n, r)) for n, r in enumerate(batch, start=1)
                )
                reply, used = await call_model(
                    self._rt.http(), provider, model, text, system=SYSTEM_PROMPT
                )
                tokens += used
                try:
                    found = clean_items(parse_reply(reply), set(titles))
                except ValueError:
                    found = []  # not JSON: skip this batch rather than read it again forever
                self._insert(user_id, found)
                self._set(user_id, read_until=max(r["ts"] for r in batch), tokens=tokens)
        except asyncio.CancelledError:
            error = "服务重启，整理中断了，请再点一次"
            raise
        except TwinError as exc:
            error = str(exc)
        except Exception as exc:
            logger.exception("mindpool: building the twin of user %s failed", user_id)
            error = f"整理失败：{exc}"[:300]
        finally:
            self._running.discard(user_id)
            self._set(user_id, refreshed_at=now(), tokens=tokens, error=error)

    # ── sharing and handing over ──────────────────────────────────────────

    def request_share(self, user_id: int) -> None:
        """Ask an admin to share what the twin holds now; later edits need a new request."""
        self._editable(user_id)
        items = shareable(self.items(user_id))
        if not items:
            raise TwinError("没有可以分享的条目：个人习惯和已关闭的条目不会分享")
        self._set(user_id, share="requested", request_items=items)

    def stop_share(self, user_id: int) -> None:
        self._editable(user_id)
        self._set(user_id, share="private", request_items=[], shared_items=[], shared_groups=[])

    def decide_share(self, user_id: int, approve: bool, group_ids: list[str]) -> None:
        twin = self.get(user_id)
        if twin is None or not twin["request_items"]:
            raise TwinError("没有待处理的分享申请")
        if approve:
            self._set(
                user_id,
                share="shared",
                shared_items=twin["request_items"],
                shared_groups=group_ids,
                request_items=[],
            )
        else:
            # What was shared before stays shared.
            self._set(
                user_id, share="shared" if twin["shared_items"] else "declined", request_items=[]
            )

    def hand_over(self, user_id: int, successor_id: int) -> None:
        """Freeze the twin and give it to a successor (0: only freeze)."""
        if self.get(user_id) is None:
            raise TwinError("这位员工没有数字分身")
        if self.running(user_id):
            raise TwinError("正在整理，等它结束再操作")
        if successor_id == user_id or (successor_id and not self._rt.user_active(successor_id)):
            raise TwinError("请选择另一位在职员工")
        self._set(user_id, status="frozen", successor_id=successor_id)

    def unfreeze(self, user_id: int) -> None:
        self._set(user_id, status="active", successor_id=0)

    # ── delivery with the company catalog ─────────────────────────────────

    def catalog_for(
        self, user_id: int
    ) -> list[tuple[dict[str, Any], dict[str, Any], list[tuple[str, bytes]]]]:
        """``(entry, meta, files)`` of the twins this person's computers get."""
        if not self.settings().enabled:
            return []
        groups = {d.group_id for d in self._rt.departments.of_user(user_id)}
        out = []
        for twin in self.all():
            owner = int(twin["user_id"])
            label = self._rt.user_label(owner)
            required = False
            if owner == user_id and twin["status"] == "active":
                if not twin["on_my_computer"]:
                    continue
                items = [i for i in self.items(owner) if i["enabled"]]
                note, required = "你的数字分身", True
            elif int(twin["successor_id"]) == user_id and twin["status"] == "frozen":
                items = shareable(self.items(owner))
                note = f"{label}移交给你的分身"
            elif twin["shared_items"] and (
                not twin["shared_groups"] or groups & set(twin["shared_groups"])
            ):
                items = twin["shared_items"]
                note = f"{label}分享的分身"
            else:
                continue
            if not items:
                continue
            ref_id = f"{REF_PREFIX}{owner}"
            meta, files = twin_expert(ref_id, twin["name"], note, items)
            entry = {
                "kind": "expert",
                "ref_id": ref_id,
                "required": required,
                "note": note,
                "group_ids": [],
                "updated_at": twin["updated_at"],
                "hash": content_hash(files, meta),
            }
            out.append((entry, meta, files))
        return out
