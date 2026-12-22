"""Company knowledge over HTTP: MCP for other AI apps, plain calls for work-mode
experts, the OAuth endpoints behind MCP, and the settings (company_knowledge.py)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from octop.api.common.public_base import resolve_public_base
from octop.api.deps import current_user

from .access import admin_user
from .auth import DeviceAuthError, authenticate_device, bearer
from .company_knowledge import READ_TOOL, SEARCH_TOOL, KnowledgeSettings
from .oauth import SCOPE, OAuthError, redirect_with
from .routes import page
from .runtime import ServerRuntime

MCP_PATH = "/api/mindpool/mcp/knowledge"
OAUTH_PATH = "/api/mindpool/oauth"
RESOURCE_METADATA = "/.well-known/oauth-protected-resource"
SERVER_METADATA = "/.well-known/oauth-authorization-server"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_BODY = 256 * 1024

public = APIRouter(tags=["mindpool"])
router = APIRouter(prefix="/api/mindpool", tags=["mindpool"])
admin = APIRouter(prefix="/api/mindpool/admin/knowledge-access", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _oauth_error(exc: OAuthError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={"error": exc.code, "error_description": exc.message},
        headers={"Cache-Control": "no-store"},
    )


# ── OAuth ────────────────────────────────────────────────────────────────────


@public.get(RESOURCE_METADATA, include_in_schema=False)
@public.get(f"{RESOURCE_METADATA}{MCP_PATH}", summary="Which sign-in the knowledge MCP needs")
async def resource_metadata(request: Request) -> dict[str, Any]:
    base = resolve_public_base(request)
    return {
        "resource": f"{base}{MCP_PATH}",
        "authorization_servers": [base],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": "公司知识库",
    }


@public.get(SERVER_METADATA, summary="OAuth endpoints of this server")
async def server_metadata(request: Request) -> dict[str, Any]:
    base = resolve_public_base(request)
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/mindpool/authorize",
        "token_endpoint": f"{base}{OAUTH_PATH}/token",
        "registration_endpoint": f"{base}{OAUTH_PATH}/register",
        "revocation_endpoint": f"{base}{OAUTH_PATH}/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": [SCOPE],
        "authorization_response_iss_parameter_supported": True,
    }


async def _read(request: Request) -> bytes:
    """The body, never more than MAX_BODY: these endpoints take callers without a sign-in."""
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BODY:
            raise HTTPException(413, "请求太大")
    return data


async def _form(request: Request) -> dict[str, str]:
    parsed = parse_qs((await _read(request)).decode("utf-8", "replace"))
    return {k: v[0] for k, v in parsed.items()}


@public.post(f"{OAUTH_PATH}/register", summary="Register an AI app (RFC 7591)")
async def oauth_register(request: Request) -> Any:
    rt = _rt(request)
    raw = await _read(request)
    try:
        if not rt.knowledge.settings().mcp:
            raise OAuthError("access_denied", "公司没有开放用其他 AI 应用连接知识库", 403)
        body = json.loads(raw)
        uris = body.get("redirect_uris") if isinstance(body, dict) else None
        if not isinstance(uris, list):
            raise OAuthError("invalid_redirect_uri", "缺少 redirect_uris")
        client = rt.oauth.register(str(body.get("client_name") or ""), [str(u) for u in uris])
    except ValueError:
        return _oauth_error(OAuthError("invalid_client_metadata", "请求不是有效的 JSON"))
    except OAuthError as exc:
        return _oauth_error(exc)
    return JSONResponse(
        status_code=201,
        content={
            "client_id": client["client_id"],
            "client_id_issued_at": client["at"],
            "client_name": client["name"],
            "redirect_uris": client["redirect_uris"],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
        headers={"Cache-Control": "no-store"},
    )


@public.post(f"{OAUTH_PATH}/token", summary="Exchange a code or refresh token")
async def oauth_token(request: Request) -> Any:
    rt = _rt(request)
    form = await _form(request)
    try:
        _check_resource(request, form.get("resource", ""))
        grant, client_id = form.get("grant_type", ""), form.get("client_id", "")
        if grant == "authorization_code":
            tokens = rt.oauth.exchange_code(
                form.get("code", ""),
                client_id,
                form.get("redirect_uri", ""),
                form.get("code_verifier", ""),
            )
        elif grant == "refresh_token":
            tokens = rt.oauth.refresh(form.get("refresh_token", ""), client_id)
        else:
            raise OAuthError("unsupported_grant_type", "不支持的授权方式")
        if not rt.user_active(tokens.pop("user_id")) or not rt.knowledge.settings().mcp:
            rt.oauth.revoke_token(tokens["access_token"])
            raise OAuthError("invalid_grant", "账号已停用，或公司关闭了这个入口")
    except OAuthError as exc:
        return _oauth_error(exc)
    return JSONResponse(content=tokens, headers={"Cache-Control": "no-store"})


@public.post(f"{OAUTH_PATH}/revoke", summary="Give up a token (RFC 7009)")
async def oauth_revoke(request: Request) -> Response:
    _rt(request).oauth.revoke_token((await _form(request)).get("token", ""))
    return Response(status_code=200)


def _check_resource(request: Request, resource: str) -> None:
    """Tokens are only for the knowledge MCP endpoint (RFC 8707)."""
    ours = f"{resolve_public_base(request)}{MCP_PATH}"
    if resource and resource.rstrip("/") != ours:
        raise OAuthError("invalid_target", f"只能授权访问 {ours}")


class AuthorizeRequest(BaseModel):
    client_id: str = Field(max_length=200)
    redirect_uri: str = Field(max_length=500)
    response_type: str = Field(default="", max_length=20)
    code_challenge: str = Field(default="", max_length=200)
    code_challenge_method: str = Field(default="", max_length=20)
    state: str = Field(default="", max_length=2000)
    resource: str = Field(default="", max_length=500)


class AuthorizeDecision(AuthorizeRequest):
    approve: bool


def _authorize_client(request: Request, body: AuthorizeRequest) -> dict[str, Any]:
    rt = _rt(request)
    try:
        if not rt.knowledge.settings().mcp:
            raise OAuthError("access_denied", "公司没有开放用其他 AI 应用连接知识库")
        _check_resource(request, body.resource)
        return rt.oauth.check_request(
            body.client_id,
            body.redirect_uri,
            body.response_type,
            body.code_challenge,
            body.code_challenge_method,
        )
    except OAuthError as exc:
        raise HTTPException(400, exc.message) from exc


@router.post("/oauth/request", summary="Which app is asking, for the approval page")
async def oauth_request(
    body: AuthorizeRequest, request: Request, user: Any = Depends(current_user)
) -> dict[str, str]:
    client = _authorize_client(request, body)
    parts = urlsplit(body.redirect_uri)
    return {
        "app": client["name"],
        "goes_to": parts.netloc if parts.scheme in ("http", "https") else f"{parts.scheme}://",
        "user": _rt(request).user_label(int(user.id)),
    }


@router.post("/oauth/decide", summary="Approve or refuse an app; returns where to go next")
async def oauth_decide(
    body: AuthorizeDecision, request: Request, user: Any = Depends(current_user)
) -> dict[str, str]:
    client = _authorize_client(request, body)
    params = {"state": body.state, "iss": resolve_public_base(request)}
    if body.approve:
        params["code"] = _rt(request).oauth.issue_code(
            client["client_id"], int(user.id), body.redirect_uri, body.code_challenge
        )
    else:
        params["error"] = "access_denied"
    return {"redirect": redirect_with(body.redirect_uri, params)}


@router.get("/me/apps", summary="AI apps the signed-in person connected")
async def my_apps(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    rt = _rt(request)
    on = rt.knowledge.settings().mcp
    return {
        "apps": rt.oauth.apps(int(user.id)),
        "mcp_url": f"{resolve_public_base(request)}{MCP_PATH}" if on else "",
    }


@router.get("/me/knowledge-access", summary="My own searches of company knowledge")
async def my_knowledge_access(
    request: Request, limit: int = 50, offset: int = 0, user: Any = Depends(current_user)
) -> dict[str, Any]:
    lim, off = page(limit, offset)
    return _rt(request).knowledge_log.list(lim, off, int(user.id))


@router.post("/me/apps/{grant_id}/revoke", summary="Disconnect one of my AI apps")
async def revoke_my_app(
    grant_id: str, request: Request, user: Any = Depends(current_user)
) -> dict[str, bool]:
    return {"revoked": _rt(request).oauth.revoke_app(int(user.id), grant_id)}


# ── MCP ──────────────────────────────────────────────────────────────────────

_TOOLS = [
    {
        "name": SEARCH_TOOL,
        "title": "检索公司知识库",
        "description": (
            "Search the company's knowledge: adopted know-how, practices, prompts and templates, "
            "and company documents this person can see. Write query as key terms, not a chat reply."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Key terms, names and synonyms."},
                "k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
            },
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": READ_TOOL,
        "title": "读取一条公司知识",
        "description": f"Read the full text of one item found by {SEARCH_TOOL}, by its id.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
]


def _text(text: str, error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": error}


async def _call_tool(rt: ServerRuntime, user_id: int, params: dict[str, Any]) -> dict[str, Any]:
    args = params.get("arguments")
    args = args if isinstance(args, dict) else {}
    if params.get("name") == SEARCH_TOOL:
        query = str(args.get("query") or "").strip()[:500]
        if not query:
            return _text("query is required", error=True)
        k = args.get("k")
        limit = min(20, max(1, k)) if isinstance(k, int) else 5
        return _text(await rt.knowledge.search(user_id, query, limit, via="app"))
    if params.get("name") == READ_TOOL:
        found = rt.knowledge.read(user_id, str(args.get("id") or ""), via="app")
        return _text(found) if found else _text("没有这条知识，或你没有权限", error=True)
    return _text(f"Unknown tool: {params.get('name')}", error=True)


@public.post(MCP_PATH, summary="Company knowledge for AI apps (MCP, Streamable HTTP)")
async def knowledge_mcp(request: Request) -> Response:
    rt = _rt(request)
    if not rt.knowledge.settings().mcp:
        return JSONResponse(
            status_code=403, content={"message": "公司没有开放用其他 AI 应用连接知识库"}
        )
    base = resolve_public_base(request)
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != base:
        return JSONResponse(status_code=403, content={"message": "origin not allowed"})
    user_id = rt.oauth.user_for_token(bearer(request))
    if user_id is None or not rt.user_active(user_id):
        return JSONResponse(
            status_code=401,
            content={"message": "sign in with your company account"},
            headers={
                "WWW-Authenticate": (
                    f'Bearer resource_metadata="{base}{RESOURCE_METADATA}{MCP_PATH}", '
                    f'scope="{SCOPE}"'
                )
            },
        )
    try:
        msg = json.loads(await _read(request))
    except ValueError:
        msg = None
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        err = {"code": -32600, "message": "one JSON-RPC 2.0 message expected"}
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "id": None, "error": err})
    if msg.get("id") is None or not msg.get("method"):
        return Response(status_code=202)  # a notification or a response: nothing to answer
    raw_params = msg.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    result: dict[str, Any]
    match msg["method"]:
        case "initialize":
            asked = params.get("protocolVersion")
            result = {
                "protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mindpool-knowledge", "title": "公司知识库", "version": "1"},
            }
        case "ping":
            result = {}
        case "tools/list":
            result = {"tools": _TOOLS}
        case "tools/call":
            result = await _call_tool(rt, user_id, params)
        case other:
            err = {"code": -32601, "message": f"Method not found: {other}"}
            return JSONResponse(content={"jsonrpc": "2.0", "id": msg["id"], "error": err})
    return JSONResponse(content={"jsonrpc": "2.0", "id": msg["id"], "result": result})


@public.api_route(MCP_PATH, methods=["GET", "DELETE"], include_in_schema=False)
async def knowledge_mcp_no_stream() -> Response:
    """No server-sent stream and no sessions here; the specification asks for 405."""
    return Response(status_code=405, headers={"Allow": "POST"})


# ── Work-mode experts ────────────────────────────────────────────────────────


class SearchBody(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    k: int = Field(default=5, ge=1, le=20)


class ReadBody(BaseModel):
    id: str = Field(max_length=64)


def _work_user(request: Request) -> int:
    rt = _rt(request)
    try:
        device = authenticate_device(request, rt).device
    except DeviceAuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    if device.mode != "work" or not rt.knowledge.settings().work_tools:
        raise HTTPException(403, "公司没有在这里开放公司知识库")
    return int(device.user_id)


@router.post("/device/knowledge/search", summary="Search company knowledge from work mode")
async def device_search(body: SearchBody, request: Request) -> dict[str, str]:
    user_id = _work_user(request)
    return {"text": await _rt(request).knowledge.search(user_id, body.query, body.k, via="work")}


@router.post("/device/knowledge/read", summary="Read one knowledge item from work mode")
async def device_read(body: ReadBody, request: Request) -> dict[str, str]:
    text = _rt(request).knowledge.read(_work_user(request), body.id, via="work")
    return {"text": text or "没有这条知识，或你没有权限。"}


# ── Admin ────────────────────────────────────────────────────────────────────


def _access_view(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    return {
        "settings": rt.knowledge.settings().model_dump(),
        "semantic": rt.knowledge.semantic_status(),
        "mcp_url": f"{resolve_public_base(request)}{MCP_PATH}",
        "groups": [{"id": d.group_id, "name": d.name} for d in rt.departments.all()],
    }


@admin.get("", summary="Who can search company knowledge, and from where")
async def get_access(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    return _access_view(request)


@admin.get("/log", summary="Who searched or read company knowledge (the view is logged)")
async def knowledge_access_log(
    request: Request,
    user_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
    user: Any = Depends(admin_user),
) -> dict[str, Any]:
    rt = _rt(request)
    lim, off = page(limit, offset)
    rt.store.log_record_view(
        viewer_id=int(user.id), owner_id=user_id or 0, record_id="", action="knowledge_log"
    )
    return rt.knowledge_log.list(lim, off, user_id, for_admin=True)


@admin.put("", summary="Open or close work-mode search and the MCP endpoint")
async def put_access(
    body: KnowledgeSettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    _rt(request).knowledge.save_settings(body, int(user.id))
    return _access_view(request)
