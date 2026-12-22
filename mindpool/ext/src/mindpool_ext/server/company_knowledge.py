"""Company knowledge search: adopted knowledge items plus server knowledge bases.

Two ways in, both answering with one person's own access: work-mode experts
(``/device/knowledge/*``, see client/company_tools.py) and other AI apps over
MCP with an OAuth sign-in (mcp_routes.py, oauth.py).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from collections import Counter
from typing import Any

from pydantic import BaseModel, Field

from .store import now

logger = logging.getLogger(__name__)

SETTINGS_NAME = "knowledge"
MAX_ITEMS = 5000
KIND_LABELS = {"knowledge": "知识", "practice": "做法", "prompt": "提问方式", "template": "模板"}
NOTHING_FOUND = "公司知识库里没有找到相关内容。"
_SNIPPET = 600

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_knowledge_vectors (
        item_id    TEXT PRIMARY KEY,
        sig        TEXT NOT NULL,
        vector     TEXT NOT NULL,
        updated_at BIGINT NOT NULL
    )""",
)
EMBED_BATCH = 64
_EMBED_CHARS = 2000

SEARCH_TOOL = "search_company_knowledge"
READ_TOOL = "read_company_knowledge"


class KnowledgeSettings(BaseModel):
    work_tools: bool = Field(
        default=True, description="Experts in work mode can search company knowledge."
    )
    mcp: bool = Field(
        default=False,
        description="Employees may connect other AI apps over MCP with their company account.",
    )
    semantic: bool = Field(
        default=True,
        description="Also match adopted knowledge by meaning, with the embedding the server's "
        "knowledge bases use, when that is set up and working; otherwise by words only.",
    )
    semantic_min: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="An item found only by meaning needs at least this similarity.",
    )


def cited_documents(passages: str) -> list[str]:
    """Names of the documents behind the passages, from the marker upstream appends."""
    from octop.infra.knowledge.citations import CITATIONS_MARKER_PREFIX, CITATIONS_MARKER_SUFFIX

    _, found, rest = passages.rpartition(CITATIONS_MARKER_PREFIX)
    if not found:
        return []
    try:
        cited = json.loads(rest.rsplit(CITATIONS_MARKER_SUFFIX, 1)[0])
    except ValueError:
        return []
    return [f"{c.get('kb_name', '')} / {c.get('filename', '')}" for c in cited]


def terms(text: str) -> Counter[str]:
    """Search terms: lower-cased words, and pairs of neighbouring Chinese characters."""
    out: Counter[str] = Counter()
    for run in re.findall(r"[a-z0-9_.+-]+|[\u4e00-\u9fff]+", text.lower()):
        if "\u4e00" <= run[0] <= "\u9fff":
            out.update([run] if len(run) == 1 else [run[i : i + 2] for i in range(len(run) - 1)])
        else:
            out[run] += 1
    return out


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def item_text(item: dict[str, Any]) -> str:
    return f"{item['title']}\n{' '.join(item.get('tags') or [])}\n{item['content']}"[:_EMBED_CHARS]


def fuse(
    by_words: list[dict[str, Any]],
    by_meaning: list[tuple[float, dict[str, Any]]],
    k: int,
    floor: float,
) -> list[dict[str, Any]]:
    """Words and meaning together (reciprocal rank fusion); an item only found by meaning
    needs ``floor`` similarity and to be close to the best match."""
    scores: dict[str, float] = {}
    keep: dict[str, dict[str, Any]] = {}
    for rank, item in enumerate(by_words):
        scores[item["id"]] = scores.get(item["id"], 0.0) + 1 / (60 + rank)
        keep[item["id"]] = item
    best = by_meaning[0][0] if by_meaning else 0.0
    words = {i["id"] for i in by_words}
    for rank, (sim, item) in enumerate(by_meaning):
        if item["id"] not in words and (sim < floor or sim < best - 0.15):
            continue
        scores[item["id"]] = scores.get(item["id"], 0.0) + 1 / (60 + rank)
        keep[item["id"]] = item
    order = sorted(scores, key=lambda i: scores[i], reverse=True)
    return [keep[i] for i in order[:k]]


def rank_items(items: list[dict[str, Any]], query: str, k: int) -> list[dict[str, Any]]:
    """The best ``k`` items for ``query``: rarer terms and title or tag hits count more."""
    wanted = terms(query)
    if not wanted:
        return []
    bodies = [terms(str(i["content"])) for i in items]
    heads = [terms(f"{i['title']} {' '.join(i['tags'])}") for i in items]
    seen_in = Counter(
        t
        for body, head in zip(bodies, heads, strict=True)
        for t in wanted
        if t in body or t in head
    )
    scored = []
    for item, body, head in zip(items, bodies, heads, strict=True):
        score = sum(
            math.log(1 + len(items) / seen_in[t]) * (3 * (t in head) + min(body[t], 3))
            for t in wanted
            if t in body or t in head
        )
        # One shared pair of characters in a long question is a coincidence.
        matched = sum(1 for t in wanted if t in body or t in head)
        if score > 0 and matched * 4 >= len(wanted):
            scored.append((score, item))
    scored.sort(key=lambda s: s[0], reverse=True)
    return [item for _, item in scored[:k]]


class CompanyKnowledge:
    def __init__(self, rt: Any) -> None:
        self._rt = rt

    def settings(self) -> KnowledgeSettings:
        body, _ = self._rt.store.get_policy(SETTINGS_NAME)
        return KnowledgeSettings.model_validate(body) if body else KnowledgeSettings()

    def save_settings(self, s: KnowledgeSettings, user_id: int) -> None:
        self._rt.store.put_policy(s.model_dump(), user_id, name=SETTINGS_NAME)

    def ensure_schema(self) -> None:
        with self._rt.server.services.db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    # ── matching by meaning ────────────────────────────────────────────────

    def _embedding_ready(self) -> str:
        """A signature of the server's knowledge embedding when it can be used, else ''."""
        if not self.settings().semantic:
            return ""
        from octop.infra.knowledge.gate import get_capability

        services = self._rt.server.services
        try:
            cap = get_capability(services.settings_repo.get, services.provider_repo)
        except Exception:  # noqa: BLE001 - not set up is the same as off
            return ""
        if not cap.get("usable"):
            return ""
        return f"{cap.get('backend')}:{cap.get('provider_id')}:{cap.get('selected_model')}"

    def _embed(self, texts: list[str]) -> list[list[float]]:
        from octop.infra.knowledge.embed import embed_knowledge_texts

        vecs: list[list[float]] = embed_knowledge_texts(self._rt.server.services, texts)
        return vecs

    def vectors(self) -> dict[str, tuple[str, list[float]]]:
        with self._rt.server.services.db.connect() as conn:
            rows = conn.execute("SELECT item_id, sig, vector FROM mindpool_knowledge_vectors")
            return {
                str(dict(r)["item_id"]): (str(dict(r)["sig"]), json.loads(dict(r)["vector"]))
                for r in rows.fetchall()
            }

    def index_vectors(self, limit: int = 500) -> dict[str, int]:
        """Embed adopted items that have no vector for the current embedding and text.

        Runs in a worker thread (the embedding call blocks)."""
        model = self._embedding_ready()
        if not model:
            return {"embedded": 0, "removed": 0}
        items = self._rt.analyzer.store.knowledge(status="approved", limit=MAX_ITEMS)
        have = self.vectors()
        todo = []
        for item in items:
            text = item_text(item)
            sig = hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()[:24]
            if have.get(str(item["id"]), ("", []))[0] != sig:
                todo.append((str(item["id"]), sig, text))
        todo = todo[:limit]
        done = 0
        for start in range(0, len(todo), EMBED_BATCH):
            batch = todo[start : start + EMBED_BATCH]
            vecs = self._embed([t for _, _, t in batch])
            with self._rt.server.services.db.transaction() as conn:
                for (iid, sig, _), vec in zip(batch, vecs, strict=True):
                    conn.execute("DELETE FROM mindpool_knowledge_vectors WHERE item_id = ?", (iid,))
                    conn.execute(
                        "INSERT INTO mindpool_knowledge_vectors(item_id, sig, vector, updated_at) "
                        "VALUES (?, ?, ?, ?)",
                        (iid, sig, json.dumps([round(x, 6) for x in vec]), now()),
                    )
            done += len(batch)
        live = {str(i["id"]) for i in items}
        gone = [iid for iid in have if iid not in live]
        if gone:
            with self._rt.server.services.db.transaction() as conn:
                for iid in gone:
                    conn.execute("DELETE FROM mindpool_knowledge_vectors WHERE item_id = ?", (iid,))
        return {"embedded": done, "removed": len(gone)}

    def semantic_status(self) -> dict[str, Any]:
        """For the admin page: whether matching by meaning is on, and how far indexing got."""
        ready = bool(self._embedding_ready())
        adopted = len(self._rt.analyzer.store.knowledge(status="approved", limit=MAX_ITEMS))
        return {"ready": ready, "items": adopted, "indexed": len(self.vectors()) if ready else 0}

    def by_meaning(
        self, items: list[dict[str, Any]], query: str, k: int
    ) -> list[tuple[float, dict[str, Any]]]:
        """Items closest in meaning to ``query``, best first; empty when not set up."""
        if not items or not query.strip() or not self._embedding_ready():
            return []
        vecs = self.vectors()
        if any(str(i["id"]) not in vecs for i in items):
            # Newly adopted items: a few now, the rest in the background.
            try:
                self.index_vectors(limit=20)
            except Exception as exc:  # noqa: BLE001 - fall back to words
                logger.warning("mindpool knowledge: embedding items failed: %s", exc)
            vecs = self.vectors()
        if not any(str(i["id"]) in vecs for i in items):
            return []
        try:
            q = self._embed([query.strip()[:_EMBED_CHARS]])[0]
        except Exception as exc:  # noqa: BLE001 - fall back to words
            logger.warning("mindpool knowledge: embedding the query failed: %s", exc)
            return []
        scored = [(cosine(q, vecs[str(i["id"])][1]), i) for i in items if str(i["id"]) in vecs]
        scored.sort(key=lambda s: s[0], reverse=True)
        return scored[:k]

    def items_for(self, user_id: int) -> list[dict[str, Any]]:
        """Adopted items for everyone, and for this person's departments."""
        mine = {d.group_id for d in self._rt.departments.of_user(user_id)}
        rows = self._rt.analyzer.store.knowledge(status="approved", limit=MAX_ITEMS)
        return [r for r in rows if not r["group_ids"] or mine & set(r["group_ids"])]

    async def search(self, user_id: int, query: str, k: int = 5, *, via: str) -> str:
        """Matching items and passages as text; each item carries an id for ``read``."""
        import asyncio

        parts = []
        mine = self.items_for(user_id)
        by_words = rank_items(mine, query, k)
        by_meaning = await asyncio.to_thread(self.by_meaning, mine, query, k * 2)
        items = (
            fuse(by_words, by_meaning, k, self.settings().semantic_min) if by_meaning else by_words
        )
        for item in items:
            content = str(item["content"])
            cut = len(content) > _SNIPPET
            more = f"\n（内容未完，用 {READ_TOOL} 读全文）" if cut else ""
            parts.append(
                f"【{KIND_LABELS.get(item['kind'], item['kind'])}】{item['title']}（id: {item['id']}）\n"
                f"{content[:_SNIPPET]}{more}"
            )
        passages = await self._passages(user_id, query, k)
        if passages:
            parts.append(f"【知识库文档】\n{passages}")
        self._rt.knowledge_log.add(
            user_id=user_id,
            via=via,
            action="search",
            items=[str(i["id"]) for i in items],
            docs=cited_documents(passages),
            found=bool(parts),
        )
        if not parts:
            return NOTHING_FOUND
        from .ops import CITE_HINT

        return "\n\n---\n\n".join(parts) + CITE_HINT

    async def _passages(self, user_id: int, query: str, k: int) -> str:
        """Passages from the server's knowledge bases this person can see."""
        from octop.infra.knowledge.retrieve import retrieve_context

        services = self._rt.server.services
        bases = services.knowledge_repo.list_visible(user_id)
        text: str = await retrieve_context(
            services,
            user_id=user_id,
            is_admin=False,
            query=query,
            knowledge_base_ids=[b.id for b in bases],
            k=k,
            locale="zh",
            visible_bases=bases,
        )
        return text

    def read(self, user_id: int, item_id: str, *, via: str) -> str | None:
        item = next((i for i in self.items_for(user_id) if i["id"] == item_id), None)
        self._rt.knowledge_log.add(
            user_id=user_id, via=via, action="read", items=[item_id[:64]], found=item is not None
        )
        return f"# {item['title']}\n\n{item['content']}" if item else None
