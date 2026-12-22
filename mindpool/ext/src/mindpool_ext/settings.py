"""Role and server address for this data directory.

Environment variables win; otherwise ``$OCTOP_HOME/mindpool/config.json``::

    {"role": "work", "server_url": "https://ai.example.com"}
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

logger = logging.getLogger(__name__)

Role = Literal["server", "work", "personal"]
ROLES: tuple[Role, ...] = ("server", "work", "personal")
# Roles that connect to a company server as a device.
CLIENT_ROLES: tuple[Role, ...] = ("work", "personal")
MODE_LABELS = {"work": "工作模式", "personal": "个人模式"}


def mode_label() -> str:
    """工作模式 or 个人模式, for messages a client shows."""
    return MODE_LABELS.get(load_settings().role or "", "工作模式")


def octop_home() -> Path:
    raw = os.environ.get("OCTOP_HOME")
    return Path(raw).expanduser() if raw else Path.home() / ".octop"


def mindpool_dir() -> Path:
    return octop_home() / "mindpool"


@dataclass(frozen=True)
class MindpoolSettings:
    role: Role | None
    server_url: str = ""

    @property
    def enabled(self) -> bool:
        return self.role is not None


def _read_file() -> dict[str, object]:
    path = mindpool_dir() / "config.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("mindpool: %s is not valid JSON; ignored", path)
        return {}
    return data if isinstance(data, dict) else {}


def load_settings() -> MindpoolSettings:
    file_cfg = _read_file()
    role_raw = os.environ.get("MINDPOOL_ROLE") or str(file_cfg.get("role") or "")
    role_raw = role_raw.strip().lower()
    role: Role | None = None
    for r in ROLES:
        if r == role_raw:
            role = r
    if role_raw and role is None:
        logger.warning("mindpool: unknown role %r; extension stays off", role_raw)
    server_url = os.environ.get("MINDPOOL_SERVER_URL") or str(file_cfg.get("server_url") or "")
    return MindpoolSettings(role=role, server_url=server_url.strip().rstrip("/"))
