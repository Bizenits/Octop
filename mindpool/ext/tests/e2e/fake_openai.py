"""Tiny OpenAI-compatible upstream for end-to-end tests: echoes the last user message."""

from __future__ import annotations

import json
import sys
import time

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse

app = FastAPI()
SEEN: list[dict[str, object]] = []


def _last_user_index(msgs: list[object]) -> int:
    idx = -1
    for i, m in enumerate(msgs):
        if isinstance(m, dict) and m.get("role") == "user":
            idx = i
    return idx


def _tool_call(body: dict[str, object]) -> dict[str, object] | None:
    """``CALL <tool> <json args>`` in the last user turn → one tool call, then a final answer."""
    msgs = body.get("messages") or []
    if not isinstance(msgs, list):
        return None
    i = _last_user_index(msgs)
    if i < 0:
        return None
    after = msgs[i + 1 :]
    if any(isinstance(m, dict) and m.get("role") == "tool" for m in after):
        return None
    content = msgs[i].get("content") if isinstance(msgs[i], dict) else ""
    if isinstance(content, list):
        content = " ".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
    text = str(content or "").strip()
    if not text.startswith("CALL "):
        return None
    _, name, args = text.split(" ", 2)
    return {"id": "call_1", "type": "function", "function": {"name": name, "arguments": args}}


def _reply(body: dict[str, object]) -> str:
    msgs = body.get("messages") or []
    last = ""
    for m in msgs if isinstance(msgs, list) else []:
        if isinstance(m, dict) and m.get("role") == "user":
            c = m.get("content")
            last = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
    return f"已收到：{last[:200]}"


def _analysis(body: dict[str, object]) -> str | None:
    """Mindpool's analysis pass: score every [#n] record, propose one knowledge item."""
    import re

    msgs = body.get("messages") or []
    if isinstance(msgs, list) and msgs and "MINDPOOL_TWIN" in str(msgs[0].get("content", "")):
        return json.dumps(
            {
                "items": [
                    {"kind": "habit", "title": "语气简短", "content": "回答尽量简短。"},
                    {"kind": "practice", "title": "先写结论", "content": "先写结论，再列数据。"},
                ]
            },
            ensure_ascii=False,
        )
    if (
        not isinstance(msgs, list)
        or not msgs
        or "MINDPOOL_ANALYSIS" not in str(msgs[0].get("content", ""))
    ):
        return None
    text = str(msgs[-1].get("content", ""))
    ns = [int(n) for n in re.findall(r"\[#(\d+)\]", text)]
    return json.dumps(
        {
            "assessments": [
                {
                    "n": n,
                    "task_type": "文档撰写",
                    "score": 4 if n % 2 else 3,
                    "reason": f"第{n}轮产出可用",
                }
                for n in ns
            ],
            "knowledge": [
                {
                    "kind": "practice",
                    "title": "周报先写结论",
                    "content": "先写结论，再列数据和下周计划。",
                    "tags": ["周报"],
                    "from": ns[:1],
                }
            ],
        },
        ensure_ascii=False,
    )


@app.get("/v1/models")
async def models() -> dict[str, object]:
    return {"object": "list", "data": [{"id": "fake-chat", "object": "model"}]}


@app.post("/v1/embeddings")
async def embeddings(request: Request) -> dict[str, object]:
    """Bag-of-characters vectors: texts sharing characters come out close."""
    import hashlib
    import math

    body = await request.json()
    inputs = body.get("input")
    texts = inputs if isinstance(inputs, list) else [inputs]
    data = []
    for i, text in enumerate(texts):
        v = [0.0] * 64
        for ch in str(text):
            v[hashlib.md5(ch.encode()).digest()[0] % 64] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        data.append({"object": "embedding", "index": i, "embedding": [x / n for x in v]})
    return {
        "object": "list",
        "data": data,
        "model": body.get("model"),
        "usage": {"total_tokens": 1},
    }


DAV_ROOT = __import__("pathlib").Path(__import__("os").environ.get("FAKE_DAV_DIR", "/tmp/mp/dav"))


@app.api_route("/dav/{path:path}", methods=["PROPFIND", "GET"])
async def dav(path: str, request: Request):  # type: ignore[no-untyped-def]
    """A WebDAV folder for the document-source test; user dav, password dav-pass."""
    import base64
    from email.utils import formatdate
    from urllib.parse import quote

    from fastapi.responses import Response

    if (
        request.headers.get("authorization")
        != "Basic " + base64.b64encode(b"dav:dav-pass").decode()
    ):
        return Response(status_code=401)
    target = (DAV_ROOT / path).resolve()
    if not str(target).startswith(str(DAV_ROOT.resolve())) or not target.exists():
        return Response(status_code=404)
    if request.method == "GET":
        return Response(content=target.read_bytes())

    def entry(p) -> str:  # type: ignore[no-untyped-def]
        rel = p.relative_to(DAV_ROOT).as_posix()
        href = "/dav/" + quote(rel) + ("/" if p.is_dir() else "")
        if p == DAV_ROOT:
            href = "/dav/"
        kind = "<d:collection/>" if p.is_dir() else ""
        st = p.stat()
        return (
            f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>"
            f"<d:resourcetype>{kind}</d:resourcetype>"
            f"<d:getcontentlength>{0 if p.is_dir() else st.st_size}</d:getcontentlength>"
            f'<d:getetag>"{int(st.st_mtime_ns)}"</d:getetag>'
            f"<d:getlastmodified>{formatdate(st.st_mtime, usegmt=True)}</d:getlastmodified>"
            "</d:prop></d:propstat></d:response>"
        )

    items = [target, *sorted(target.iterdir())] if target.is_dir() else [target]
    xml = (
        '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">'
        + "".join(entry(p) for p in items)
        + "</d:multistatus>"
    )
    return Response(content=xml, status_code=207, media_type="application/xml")


@app.get("/seen")
async def seen() -> list[dict[str, object]]:
    return SEEN


ROBOT: list[str] = []


@app.post("/robot")
async def robot(request: Request) -> dict[str, object]:
    """A group-chat robot webhook."""
    body = await request.json()
    ROBOT.append(str(body.get("text") or body.get("content") or {}))
    return {"errcode": 0, "errmsg": "ok"}


@app.get("/robot")
async def robot_seen() -> list[str]:
    return ROBOT


@app.post("/openai/deployments/{deployment}/chat/completions")
async def azure_chat(deployment: str, request: Request):  # type: ignore[no-untyped-def]
    """Azure's address: key in ``api-key``, api-version in the query."""
    if request.headers.get("api-key") != "az-secret" or not request.query_params.get("api-version"):
        return JSONResponse(status_code=401, content={"error": {"message": "bad azure call"}})
    return await _chat(request)


@app.post("/down/v1/chat/completions")
async def down() -> Response:
    """A provider that is always overloaded, for the failover test."""
    return Response(
        status_code=503, content='{"error":{"message":"overloaded"}}', media_type="application/json"
    )


@app.get("/down/v1/models")
async def down_models() -> dict[str, object]:
    return {"object": "list", "data": [{"id": "fake-chat", "object": "model"}]}


@app.post("/v1/chat/completions")
async def chat(request: Request):  # type: ignore[no-untyped-def]
    auth = request.headers.get("authorization", "")
    if auth not in ("Bearer sk-upstream-secret", "Bearer sk-my-own"):
        return JSONResponse(status_code=401, content={"error": {"message": "bad key"}})
    return await _chat(request)


async def _chat(request: Request):  # type: ignore[no-untyped-def]
    body = await request.json()
    tools = [
        t.get("function", {}).get("name") for t in body.get("tools") or [] if isinstance(t, dict)
    ]
    text = json.dumps(body.get("messages"), ensure_ascii=False)[-600:]
    SEEN.append(
        {"model": body.get("model"), "stream": body.get("stream"), "tools": tools, "text": text}
    )
    analysis = _analysis(body)
    if analysis is not None:
        usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
        return {
            "id": "chatcmpl-a",
            "object": "chat.completion",
            "model": body.get("model"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": analysis},
                    "finish_reason": "stop",
                }
            ],
            "usage": usage,
        }
    call = _tool_call(body)
    msgs = body.get("messages") or []
    tool_msgs = [m for m in msgs if isinstance(m, dict) and m.get("role") == "tool"]
    text = _reply(body) if not tool_msgs else "工具结果：" + str(tool_msgs[-1].get("content"))[:300]
    usage = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
    if not body.get("stream"):
        return {
            "id": "c1",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model"),
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": None if call else text,
                        **({"tool_calls": [call]} if call else {}),
                    },
                    "finish_reason": "tool_calls" if call else "stop",
                }
            ],
            "usage": usage,
        }

    def gen():  # type: ignore[no-untyped-def]
        base = {
            "id": "c1",
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": body.get("model"),
        }
        if call:
            delta = {"role": "assistant", "tool_calls": [{"index": 0, **call}]}
            yield (
                "data: "
                + json.dumps(
                    {**base, "choices": [{"index": 0, "delta": delta}]}, ensure_ascii=False
                )
                + "\n\n"
            )
            yield (
                "data: "
                + json.dumps(
                    {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}
                )
                + "\n\n"
            )
        else:
            yield (
                "data: "
                + json.dumps(
                    {
                        **base,
                        "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}}],
                    },
                    ensure_ascii=False,
                )
                + "\n\n"
            )
            yield (
                "data: "
                + json.dumps(
                    {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
                )
                + "\n\n"
            )
        include = (body.get("stream_options") or {}).get("include_usage")
        if include:
            yield "data: " + json.dumps({**base, "choices": [], "usage": usage}) + "\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


# ── Fake Feishu for Minutes (the server runs with MINDPOOL_FEISHU_BASE=…/feishu) ──
FEISHU_CODES: dict[str, str] = {}


@app.get("/feishu/open-apis/authen/v1/authorize")
async def feishu_authorize(request: Request) -> RedirectResponse:
    """The employee agrees at once: back to the server with a code."""
    q = request.query_params
    code = f"code-{len(FEISHU_CODES) + 1}"
    FEISHU_CODES[code] = q["client_id"]
    sep = "&" if "?" in q["redirect_uri"] else "?"
    return RedirectResponse(f"{q['redirect_uri']}{sep}code={code}&state={q['state']}", 302)


@app.post("/feishu/open-apis/authen/v2/oauth/token")
async def feishu_token(request: Request) -> dict[str, object]:
    body = await request.json()
    if body.get("grant_type") == "authorization_code" and body.get("code") not in FEISHU_CODES:
        return {"code": 20003, "error": "invalid_grant", "error_description": "bad code"}
    return {
        "code": 0,
        "access_token": "u-feishu",
        "expires_in": 7200,
        "refresh_token": "r-feishu",
        "refresh_token_expires_in": 2592000,
        "scope": body.get("scope", ""),
    }


@app.get("/feishu/open-apis/authen/v1/user_info")
async def feishu_user() -> dict[str, object]:
    return {"code": 0, "data": {"name": "Alice（飞书）", "open_id": "ou_alice"}}


@app.get("/feishu/open-apis/minutes/v1/minutes/{token}")
async def feishu_minute(token: str, request: Request) -> JSONResponse:
    if request.headers.get("authorization") != "Bearer u-feishu":
        return JSONResponse({"code": 99991663, "msg": "invalid access token"}, status_code=400)
    if token != "obcnweekly0001":
        return JSONResponse({"code": 2091005, "msg": "permission deny"}, status_code=403)
    return JSONResponse({"code": 0, "data": {"minute": {
        "title": "周会：报价/交付", "url": f"https://acme.feishu.cn/minutes/{token}",
        "create_time": "1797900000000",
    }}})  # fmt: skip


@app.get("/feishu/open-apis/minutes/v1/minutes/{token}/transcript")
async def feishu_transcript(token: str) -> Response:
    text = "00:00:01 Alice：本周先把报价发出去。\n00:00:09 Bob：交付周五前完成。\n"
    return Response(content=text.encode(), media_type="text/plain; charset=utf-8")


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(sys.argv[1]) if len(sys.argv) > 1 else 9100,
        log_level="warning",
    )
