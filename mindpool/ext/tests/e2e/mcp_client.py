"""An AI app connecting to company knowledge with the official MCP client.

python mcp_client.py <server> <employee login token> [query]
The browser step (sign in, click allow) is done over the same API the page uses.
"""

from __future__ import annotations

import asyncio
import sys
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientMetadata

SERVER, LOGIN = sys.argv[1], sys.argv[2]
QUERY = sys.argv[3] if len(sys.argv) > 3 else "周报 结论"
CALLBACK = "http://127.0.0.1:5599/callback"


class Memory(TokenStorage):
    tokens = None
    client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client_info):
        self.client = client_info


async def main() -> None:
    came_back: dict[str, str] = {}

    async def approve(url: str) -> None:
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        print("   sign-in page:", urlsplit(url).path, "resource:", bool(q.get("resource")))
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {LOGIN}"}) as c:
            asked = await c.post(f"{SERVER}/api/mindpool/oauth/request", json=q)
            print("   page shows:", asked.json())
            r = await c.post(f"{SERVER}/api/mindpool/oauth/decide", json={**q, "approve": True})
        back = parse_qs(urlsplit(r.json()["redirect"]).query)
        came_back.update({k: v[0] for k, v in back.items()})

    async def callback() -> tuple[str, str | None]:
        return came_back["code"], came_back.get("state")

    storage = Memory()
    auth = OAuthClientProvider(
        server_url=f"{SERVER}/api/mindpool/mcp/knowledge",
        client_metadata=OAuthClientMetadata(
            client_name="Test AI app",
            redirect_uris=[CALLBACK],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
        ),
        storage=storage,
        redirect_handler=approve,
        callback_handler=callback,
    )
    async with (
        streamablehttp_client(f"{SERVER}/api/mindpool/mcp/knowledge", auth=auth) as (r, w, _),
        ClientSession(r, w) as s,
    ):
        info = await s.initialize()
        print("   connected:", info.serverInfo.name, info.protocolVersion)
        print("   tools:", [t.name for t in (await s.list_tools()).tools])
        found = await s.call_tool("search_company_knowledge", {"query": QUERY})
        print("   found:", found.content[0].text.replace("\n", " ")[:120])
    print("TOKEN", storage.tokens.access_token)


asyncio.run(main())
