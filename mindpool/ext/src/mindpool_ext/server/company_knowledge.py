"""Company knowledge search: adopted knowledge items plus server knowledge bases.

Two ways in, both answering with one person's own access: work-mode experts
(``/device/knowledge/*``, see client/company_tools.py) and other AI apps over
MCP with an OAuth sign-in (mcp_routes.py, oauth.py).
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any

from pydantic import BaseModel, Field

SETTINGS_NAME = "knowledge"
MAX_ITEMS = 5000
KIND_LABELS = {"knowledge": "知识", "practice": "做法", "prompt": "提问方式", "template": "模板"}
NOTHING_FOUND = "公司知识库里没有找到相关内容。"
_SNIPPET = 600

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

    def items_for(self, user_id: int) -> list[dict[str, Any]]:
        """Adopted items for everyone, and for this person's departments."""
        mine = {d.group_id for d in self._rt.departments.of_user(user_id)}
        rows = self._rt.analyzer.store.knowledge(status="approved", limit=MAX_ITEMS)
        return [r for r in rows if not r["group_ids"] or mine & set(r["group_ids"])]

    async def search(self, user_id: int, query: str, k: int = 5, *, via: str) -> str:
        """Matching items and passages as text; each item carries an id for ``read``."""
        parts = []
        items = rank_items(self.items_for(user_id), query, k)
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
