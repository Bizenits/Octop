"""Where and how to call a provider's chat endpoint: plain OpenAI protocol, or Azure."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit

# Latest dated data-plane version Microsoft lists as generally available.
AZURE_API_VERSION = "2024-10-21"


def _azure_url(base_url: str, deployment: str, api_version: str) -> str:
    """Azure chat URL for a deployment.

    ``https://<res>.openai.azure.com/openai/v1`` is Azure's OpenAI-style address:
    the deployment goes in the body as the model. Any other address gets the
    classic ``/openai/deployments/<deployment>`` path with an api-version, taken
    from the address's own query, the provider's settings, or the default.
    """
    parts = urlsplit(base_url)
    path = parts.path.rstrip("/")
    if path.endswith("/chat/completions"):
        path = path[: -len("/chat/completions")]
    if path.endswith("/openai/v1"):
        return urlunsplit((parts.scheme, parts.netloc, f"{path}/chat/completions", "", ""))
    version = (parse_qs(parts.query).get("api-version") or [api_version])[0]
    root = path.split("/openai", 1)[0]
    full = f"{root}/openai/deployments/{quote(deployment, safe='')}/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc, full, f"api-version={quote(version)}", ""))


def chat_endpoint(provider: Any, model: str) -> tuple[str, dict[str, str]]:
    """``(url, headers)`` for one chat completion of ``model`` at ``provider``."""
    from octop.infra.agents.providers.probe import provider_headers

    headers = {**provider_headers(provider), "Content-Type": "application/json"}
    if provider.kind == "azure":
        try:
            extra = json.loads(getattr(provider, "extra_json", None) or "{}")
        except ValueError:
            extra = {}
        version = str(extra.get("api_version") or AZURE_API_VERSION)
        headers["api-key"] = provider.api_key
        return _azure_url(provider.base_url or "", model, version), headers
    headers["Authorization"] = f"Bearer {provider.api_key}"
    base = (provider.base_url or "https://api.openai.com/v1").rstrip("/")
    return f"{base}/chat/completions", headers
