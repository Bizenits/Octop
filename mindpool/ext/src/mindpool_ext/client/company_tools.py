"""Company knowledge search as built-in tools of every work-mode expert.

Octop builds an expert's knowledge tools through one function, looked up when
the expert starts; ``install`` wraps it to add the company's two tools. The
search itself runs on the company server with this employee's access.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

import httpx
from pydantic import Field

if TYPE_CHECKING:
    from .runtime import ClientRuntime

SEARCH_DESCRIPTION = (
    "检索公司知识库：同事沉淀下来的知识、做法、提问方式、模板，以及公司文档。"
    "遇到公司内部的制度、流程、产品、客户、术语或惯用格式时，先用它查，再动手。"
    "query 写关键词（名称、术语、同义词），不要写成聊天的话。只引用查到的内容，查不到就说明。"
)
READ_DESCRIPTION = "按 id 读取 search_company_knowledge 查到的一条公司知识的全文。"

_active: CompanyTools | None = None


class CompanyTools:
    def __init__(self, rt: ClientRuntime) -> None:
        self._rt = rt
        self._built_with = False

    @property
    def enabled(self) -> bool:
        return self._rt.mode == "work" and bool(self._rt.state.bundle.get("company_knowledge"))

    def take_change(self) -> bool:
        """Whether running experts were built with another setting than the current one."""
        changed = self.enabled != self._built_with
        self._built_with = self.enabled
        return changed

    async def _ask(self, what: str, body: dict[str, Any]) -> str:
        if not self.enabled:
            return "公司没有开放公司知识库检索。"
        try:
            text = await self._rt.ask_server(f"/api/mindpool/device/knowledge/{what}", body)
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            return f"公司知识库暂时查不了：{exc}"
        return text

    def build(self) -> list[Any]:
        from langchain_core.tools import StructuredTool

        async def search_company_knowledge(
            query: Annotated[str, Field(description="关键词", max_length=500)],
            k: Annotated[int, Field(description="最多返回几条", ge=1, le=20)] = 5,
        ) -> str:
            return await self._ask("search", {"query": query, "k": k})

        async def read_company_knowledge(
            id: Annotated[str, Field(description="检索结果里的 id", max_length=64)],
        ) -> str:
            return await self._ask("read", {"id": id})

        return [
            StructuredTool.from_function(
                coroutine=search_company_knowledge,
                name="search_company_knowledge",
                description=SEARCH_DESCRIPTION,
            ),
            StructuredTool.from_function(
                coroutine=read_company_knowledge,
                name="read_company_knowledge",
                description=READ_DESCRIPTION,
            ),
        ]

    def install(self) -> None:
        global _active
        first = _active is None
        _active = self
        if not first:
            return
        from octop.infra.knowledge import tools as upstream

        original = upstream.build_knowledge_tools

        def build_knowledge_tools(services: Any) -> list[Any]:
            tools: list[Any] = list(original(services))
            if _active is not None and _active.enabled:
                tools += _active.build()
            if _active is not None and _active._rt.mode == "work":
                from . import project_tools

                tools += project_tools.build(_active._rt)
            return tools

        upstream.build_knowledge_tools = build_knowledge_tools
