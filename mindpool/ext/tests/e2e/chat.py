"""Send one turn to an agent over the dashboard chat WebSocket and print the frames.

Usage: chat.py BASE TOKEN AGENT_ID TEXT [THREAD_ID]
"""

from __future__ import annotations

import asyncio
import json
import sys

import httpx
import websockets


async def main() -> None:
    base, token, agent, text = sys.argv[1:5]
    thread = sys.argv[5] if len(sys.argv) > 5 else ""
    h = {"authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(base_url=base, headers=h) as c:
        if not thread:
            r = await c.post(f"/api/agents/{agent}/threads", json={})
            r.raise_for_status()
            data = r.json()
            thread, key = data["thread_id"], data.get("session_key", "")
        else:
            key = ""
    ws_url = base.replace("http", "ws") + f"/api/agents/{agent}/chat/ws?token={token}"
    async with websockets.connect(ws_url, max_size=None) as ws:
        msg = {
            "type": "user_turn",
            "text": text,
            "thread_id": thread,
            "messages": [{"role": "user", "content": text}],
        }
        if key:
            msg["session_key"] = key
        await ws.send(json.dumps(msg))
        types: list[str] = []
        failed = False
        try:
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=60)
                f = json.loads(raw)
                t = str(f.get("type"))
                types.append(t)
                if t in ("error",):
                    print("ERROR", f)
                    failed = True
                if t in ("text", "text_delta", "message", "assistant"):
                    print("TEXT", json.dumps(f, ensure_ascii=False)[:300])
                if t in ("tool_start", "tool_end", "tool_result", "tool_call"):
                    print("TOOL", json.dumps(f, ensure_ascii=False)[:400])
                if t in ("done", "turn_end", "turn_done", "end", "final"):
                    print("END", json.dumps(f, ensure_ascii=False)[:600])
                    break
                if t == "turn.ended" and failed:
                    break  # a failed turn sends no "done"
        except TimeoutError:
            print("timeout")
        print("thread", thread, "frames", sorted(set(types)))


asyncio.run(main())
