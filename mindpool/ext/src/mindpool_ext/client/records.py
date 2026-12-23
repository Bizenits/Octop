"""Work records on the work instance: build one per AI turn, redact, queue, upload.

Source of truth is upstream's ``thread_messages`` projection (rows of a turn are
appended together once the turn ends) plus the per-turn file checkpoints. Each
turn becomes one record (see ``records_shape``). Records are redacted and cut to
the company's record level here, before they leave this computer, then kept in a
small local queue (``$OCTOP_HOME/mindpool/records.db``) until the server has
them, so nothing is lost while offline.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..records_shape import FILE_CONTENT_CAP, Redactor, shape_record
from ..settings import mindpool_dir
from .memory_rules import MEMORY_TOOLS
from .projects import Project, load_projects

ROW_BATCH = 2000
UPLOAD_BATCH = 50
QUEUE_LIMIT = 20_000
# A turn's checkpoint file is written right around the time its rows land.
SETTLE_SECONDS = 15


def queue_path() -> Path:
    return mindpool_dir() / "records.db"


class RecordQueue:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or queue_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS queue ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " record_id TEXT NOT NULL UNIQUE,"
                " body TEXT NOT NULL)"
            )

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def put(self, records: list[dict[str, Any]]) -> None:
        with self._conn() as c:
            for r in records:
                c.execute(
                    "INSERT OR REPLACE INTO queue(record_id, body) VALUES (?, ?)",
                    (r["record_id"], json.dumps(r, ensure_ascii=False)),
                )
            # Never let an offline computer grow the queue without bound.
            c.execute(
                "DELETE FROM queue WHERE id NOT IN (SELECT id FROM queue ORDER BY id DESC LIMIT ?)",
                (QUEUE_LIMIT,),
            )

    def peek(self, limit: int = UPLOAD_BATCH) -> list[tuple[int, dict[str, Any]]]:
        with self._conn() as c:
            rows = c.execute("SELECT id, body FROM queue ORDER BY id LIMIT ?", (limit,)).fetchall()
        return [(int(i), json.loads(b)) for i, b in rows]

    def drop(self, ids: list[int]) -> None:
        if not ids:
            return
        with self._conn() as c:
            c.executemany("DELETE FROM queue WHERE id = ?", [(i,) for i in ids])

    def size(self) -> int:
        with self._conn() as c:
            row = c.execute("SELECT COUNT(*) FROM queue").fetchone()
        return int(row[0]) if row else 0


# ── Building records ─────────────────────────────────────────────────────────


def _data(message_json: str) -> dict[str, Any]:
    try:
        m = json.loads(message_json)
    except ValueError:
        return {}
    if isinstance(m, dict):
        d = m.get("data", m)
        return d if isinstance(d, dict) else {}
    return {}


def _text_and_reasoning(content: Any) -> tuple[str, str]:
    """Plain text and thinking from a LangChain message content (str or parts)."""
    if isinstance(content, str):
        return content, ""
    texts: list[str] = []
    thoughts: list[str] = []
    for part in content if isinstance(content, list) else []:
        if isinstance(part, str):
            texts.append(part)
            continue
        if not isinstance(part, dict):
            continue
        kind = part.get("type")
        if kind == "text":
            texts.append(str(part.get("text") or ""))
        elif kind in ("thinking", "reasoning"):
            thoughts.append(
                str(part.get("thinking") or part.get("reasoning") or part.get("text") or "")
            )
    return "\n".join(t for t in texts if t), "\n".join(t for t in thoughts if t)


def _args_text(args: Any) -> str:
    if isinstance(args, str):
        return args
    try:
        return json.dumps(args, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(args)


def _kind(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _files(changes: list[dict[str, Any]], rel: Callable[[str], str]) -> list[dict[str, Any]]:
    import difflib

    out = []
    for c in changes:
        if not isinstance(c, dict):
            continue
        path = rel(str(c.get("path") or ""))
        before, after = c.get("before"), c.get("after")
        op = "added" if before is None else ("deleted" if after is None else "modified")
        f: dict[str, Any] = {"path": path, "op": op, "kind": _kind(path)}
        if isinstance(after, str):
            f["size"] = len(after.encode("utf-8"))
        if op == "added" and isinstance(after, str) and len(after) <= FILE_CONTENT_CAP:
            f["content"] = after
        elif op == "modified" and isinstance(before, str) and isinstance(after, str):
            diff = "".join(
                difflib.unified_diff(
                    before.splitlines(keepends=True),
                    after.splitlines(keepends=True),
                    fromfile=f"a/{path}",
                    tofile=f"b/{path}",
                )
            )
            f["diff"] = diff
        out.append(f)
    return out


class TurnReader:
    """Reads finished turns from upstream tables and checkpoint files."""

    def __init__(
        self,
        db: Any,
        thread_info: Callable[[str], tuple[str, str]],
        checkpoint_root: Callable[[Project], Path | None],
    ) -> None:
        self._db = db
        self._thread_info = thread_info  # thread_id → (title, agent_id)
        self._checkpoint_root = checkpoint_root

    def max_row_id(self) -> int:
        with self._db.connect() as conn:
            row = conn.execute("SELECT MAX(id) AS m FROM thread_messages").fetchone()
        return int((dict(row).get("m") if row is not None else 0) or 0)

    def read(self, cursor: int, now: float | None = None) -> tuple[list[dict[str, Any]], int]:
        """Records for turns after ``cursor``, and the new cursor."""
        with self._db.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, thread_id, role, message_id, created_at, message_json "
                    "FROM thread_messages WHERE id > ? ORDER BY id LIMIT ?",
                    (cursor, ROW_BATCH),
                ).fetchall()
            ]
        if not rows:
            return [], cursor
        t = time.time() if now is None else now
        turns: dict[str, list[list[dict[str, Any]]]] = {}
        for r in rows:
            per_thread = turns.setdefault(str(r["thread_id"]), [])
            if r["role"] == "human" or not per_thread:
                per_thread.append([])
            per_thread[-1].append(r)
        records: list[dict[str, Any]] = []
        new_cursor = int(rows[-1]["id"])
        hold_from: int | None = None
        if len(rows) == ROW_BATCH:
            # The batch may end inside a turn: leave that turn for the next read,
            # unless it is the whole batch (one enormous turn).
            tail = turns[str(rows[-1]["thread_id"])][-1]
            if int(tail[0]["id"]) > int(rows[0]["id"]):
                hold_from = int(tail[0]["id"])
        projects = {p.agent_id: p for p in load_projects()}
        for thread_id, thread_turns in turns.items():
            for i, turn in enumerate(thread_turns):
                last = i == len(thread_turns) - 1
                if last and t - int(turn[-1]["created_at"]) < SETTLE_SECONDS:
                    first = int(turn[0]["id"])
                    hold_from = first if hold_from is None else min(hold_from, first)
                    continue
                rec = self._record(thread_id, turn, projects)
                if rec is not None:
                    records.append(rec)
        if hold_from is not None:
            new_cursor = hold_from - 1
            records = [r for r in records if r["_first_row"] < hold_from]
        for r in records:
            r.pop("_first_row", None)
        return records, new_cursor

    def _record(
        self, thread_id: str, turn: list[dict[str, Any]], projects: dict[str, Project]
    ) -> dict[str, Any] | None:
        question = ""
        answers: list[str] = []
        thoughts: list[str] = []
        tools: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        model = ""
        in_tok = out_tok = 0
        duration = 0
        ai_ids: list[str] = []
        for r in turn:
            d = _data(str(r["message_json"]))
            role = r["role"]
            if role == "human":
                question, _ = _text_and_reasoning(d.get("content"))
            elif role == "ai":
                text, thought = _text_and_reasoning(d.get("content"))
                kw = d.get("additional_kwargs") or {}
                thought = thought or str(kw.get("reasoning_content") or "")
                if text:
                    answers.append(text)
                if thought:
                    thoughts.append(thought)
                usage = kw.get("context_usage") or {}
                in_tok += int(usage.get("input_tokens") or 0)
                out_tok += int(usage.get("output_tokens") or 0)
                duration = int(kw.get("turn_duration_ms") or duration)
                meta = d.get("response_metadata") or {}
                model = str(meta.get("model_name") or model)
                for call in d.get("tool_calls") or []:
                    cid = str(call.get("id") or len(order))
                    tools[cid] = {
                        "name": str(call.get("name") or ""),
                        "status": "pending",
                        "args": _args_text(call.get("args")),
                        "result": "",
                    }
                    order.append(cid)
                if r.get("message_id"):
                    ai_ids.append(str(r["message_id"]))
            elif role == "tool":
                cid = str(d.get("tool_call_id") or "")
                text, _ = _text_and_reasoning(d.get("content"))
                entry = tools.get(cid)
                if entry is None:
                    entry = {"name": str(d.get("name") or ""), "args": ""}
                    tools[cid or f"t{len(order)}"] = entry
                    order.append(cid or f"t{len(order)}")
                entry["status"] = str(d.get("status") or "success")
                entry["result"] = text
        if not question and not answers and not tools:
            return None
        title, agent_id = self._thread_info(thread_id)
        project = projects.get(agent_id)
        files: list[dict[str, Any]] = []
        reverted = False
        if project is not None:
            root = self._checkpoint_root(project)
            if root is not None:
                for mid in reversed(ai_ids):
                    path = root / thread_id / f"{mid}.json"
                    if not path.is_file():
                        continue
                    try:
                        state = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        break
                    if isinstance(state, list):
                        state = {"reverted": False, "changes": state}
                    reverted = bool(state.get("reverted"))
                    files = _files(list(state.get("changes") or []), _rel_fn(project))
                    break
        first = turn[0]
        return {
            "_first_row": int(first["id"]),
            "record_id": f"{thread_id}:{first.get('message_id') or first['id']}",
            "ts": int(first["created_at"]),
            "thread_id": thread_id,
            "title": title,
            "project": {
                "alias": project.alias if project else "",
                "name": project.name if project else "",
            },
            "question": question,
            "answer": "\n\n".join(answers),
            "reasoning": "\n\n".join(thoughts),
            "tools": [tools[c] for c in order if c in tools],
            "files": files,
            "model": model,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "duration_ms": duration,
            "outcome": "reverted" if reverted else "ok",
        }


def _rel_fn(p: Project) -> Callable[[str], str]:
    root = Path(p.path)

    def rel(host_path: str) -> str:
        try:
            return Path(host_path).relative_to(root).as_posix()
        except ValueError:
            return host_path.lstrip("/")

    return rel


def prepare(records: list[dict[str, Any]], bundle: dict[str, Any]) -> list[dict[str, Any]]:
    """Redact, then keep only what the company's record level allows."""
    redactor = Redactor(bundle.get("redact_patterns") or [])
    level = str(bundle.get("record_level") or "metadata")
    out = []
    for rec in records:
        if bundle.get("mode") == "personal":
            # Personal memory stays on this computer, also when records are uploaded.
            for t in rec.get("tools") or []:
                if t.get("name") in MEMORY_TOOLS:
                    t["args"] = t["result"] = ""
        redactor.record(rec)
        shaped = shape_record(rec, level)
        shaped["record_id"] = rec["record_id"]
        shaped["ts"] = rec["ts"]
        out.append(shaped)
    return out


def timeline_turns(
    rows: list[dict[str, Any]],
    question_cap: int = 300,
    answer_cap: int = 300,
    args_cap: int = 200,
) -> list[dict[str, Any]]:
    """Turns of the given message rows (oldest first), each with its steps in order.

    For the project's timeline; nothing is uploaded. The newest turn may still
    be running: its last step has no result yet.
    """
    out: list[dict[str, Any]] = []
    by_thread: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = _data(str(r["message_json"]))
        tid = str(r["thread_id"])
        cur = by_thread.get(tid)
        if r["role"] == "human" or cur is None:
            question, _ = _text_and_reasoning(d.get("content"))
            cur = {
                "thread_id": tid,
                "question": question[:question_cap],
                "started_at": int(r["created_at"]),
                "ended_at": int(r["created_at"]),
                "steps": [],
                "answer": "",
            }
            by_thread[tid] = cur
            out.append(cur)
            if r["role"] == "human":
                continue
        cur["ended_at"] = int(r["created_at"])
        if r["role"] == "ai":
            text, _ = _text_and_reasoning(d.get("content"))
            if text:
                cur["answer"] = text[:answer_cap]
            for call in d.get("tool_calls") or []:
                cur["steps"].append(
                    {
                        "id": str(call.get("id") or ""),
                        "tool": str(call.get("name") or ""),
                        "args": _args_text(call.get("args"))[:args_cap],
                        "status": "running",
                        "at": int(r["created_at"]),
                    }
                )
        elif r["role"] == "tool":
            cid = str(d.get("tool_call_id") or "")
            step = next((s for s in cur["steps"] if s["id"] == cid and cid), None)
            if step is None:
                step = {
                    "id": cid,
                    "tool": str(d.get("name") or ""),
                    "args": "",
                    "at": int(r["created_at"]),
                }
                cur["steps"].append(step)
            step["status"] = "error" if str(d.get("status") or "") == "error" else "done"
    return out
