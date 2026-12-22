"""What the extension relies on inside Octop; run after every upstream merge."""

from __future__ import annotations

import inspect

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
