"""What the extension relies on inside Octop; run after every upstream merge."""

from __future__ import annotations

import inspect
import uuid

from mindpool_ext.client import projects


def test_folder_projects_never_get_computer_use(monkeypatch):
    from octop.infra.agents.manager import AgentManager

    seen = []
    monkeypatch.setattr(
        AgentManager, "_prepare_stream_request", lambda self, agent_id, req: seen.append(req) or req
    )
    monkeypatch.setattr(projects, "is_project_expert", lambda agent_id: agent_id == "proj")
    projects.install_project_limits()
    asked = {"mcp_servers": ["open-computer-use__a1", "feishu__b2"]}
    AgentManager._prepare_stream_request(None, "proj", asked)
    AgentManager._prepare_stream_request(None, "other", asked)
    assert [r["mcp_servers"] for r in seen] == [["feishu__b2"], asked["mcp_servers"]]


def test_calls_the_extension_wraps_are_where_it_expects_them():
    from octop.api.routers import connectors as routes
    from octop.infra.agents.manager import AgentManager
    from octop.infra.agents.security.policy_store import SecuritySettingsStore
    from octop.infra.connectors.service import ConnectorService
    from octop.infra.db.repos.connectors import ConnectorRepo
    from octop.infra.knowledge import tools as knowledge

    assert callable(routes.list_catalog) and callable(SecuritySettingsStore.save)
    assert all(callable(getattr(ConnectorRepo, n)) for n in ("create", "list_visible"))
    assert callable(ConnectorService.get_custom_servers)
    # Looked up at call time, so replacing the module's function takes effect.
    source = inspect.getsource(AgentManager)
    assert (
        "import (  # noqa: PLC0415\n            KnowledgeToolServices,\n            build_knowledge_tools,"
        in source
    )
    assert list(inspect.signature(knowledge.build_knowledge_tools).parameters)[0] == "services"
    # Both ways to run an expert prepare the request through the wrapped call.
    assert source.count("self._prepare_stream_request(agent_id, request)") == 2


def test_memory_and_sign_in_calls_batch_11_wraps():
    from octop_memory.service import MemoryService

    from octop.api.middleware import jwt_auth
    from octop.infra.auth.mfa import MfaService

    # Extraction can stop at candidates, and the turn's own hook goes through it.
    assert "promote" in inspect.signature(MemoryService.extract).parameters
    # Looked up at call time, so an administrator without the second step is one nowhere.
    assert list(inspect.signature(jwt_auth.authenticate_request).parameters) == [
        "request",
        "server",
    ]
    assert "authenticate_request(request, " in inspect.getsource(jwt_auth.install)
    assert callable(MfaService.has_verified_factor)


def test_calls_outside_a_conversation_are_background():
    from mindpool_ext.client.relay import _conversation
    from octop_harness.llm import session_header

    assert "return uuid.uuid4().hex" in inspect.getsource(session_header)
    assert _conversation(uuid.uuid4().hex) == ""
    assert _conversation("thr_01MAEWVKWP638ZC5BWX94WZK6B") == "thr_01MAEWVKWP638ZC5BWX94WZK6B"


def test_live_view_reaches_running_turns_the_way_it_expects():
    """Batch 19 reads which turns are running and stops them like the Stop button."""
    from octop.api.routers.chat import history
    from octop.infra.agents.manager import AgentManager
    from octop.infra.gateway.ws.ws_hub import WebSocketHub

    assert callable(WebSocketHub.is_turn_active)
    assert "self._thread_execution_locks" in inspect.getsource(AgentManager._thread_execution_lock)
    assert callable(AgentManager.cancel_stream)
    # The upstream Stop route does what live.cancel_turn repeats.
    body = inspect.getsource(history.cancel_thread_turn)
    for step in (
        "mark_cancelling",
        "discard",
        "mark_turn_stopped",
        "cancel_stream",
        "session_executions",
    ):
        assert step in body
