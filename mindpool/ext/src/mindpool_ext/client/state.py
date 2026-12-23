"""Work-instance state kept in ``$OCTOP_HOME/mindpool/client.json`` (mode 0600)."""

from __future__ import annotations

import json
import os
import secrets
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..settings import load_settings, mindpool_dir

# not_enrolled → pending → enrolled ⇄ offline; revocation → locked.
STATUSES = (
    "unconfigured",
    "not_enrolled",
    "pending",
    "enrolled",
    "offline",
    "locked",
    "upgrade_required",
)


@dataclass
class ClientState:
    instance_id: str = ""
    status: str = "not_enrolled"
    device_token: str = ""
    device: dict[str, Any] = field(default_factory=dict)
    user: dict[str, Any] = field(default_factory=dict)
    bundle: dict[str, Any] = field(default_factory=dict)
    last_sync_at: int = 0
    last_error: str = ""
    pending: dict[str, Any] = field(default_factory=dict)
    usage_cursor: int = 0
    events_sent: int = 0
    # Work records: last thread_messages row turned into a record, and how many
    # the server has. -1 = not started (set on first consent, so turns from
    # before the employee confirmed the notice are never uploaded).
    records_cursor: int = -1
    records_sent: int = 0
    # Version of the work-record notice the employee confirmed on this computer.
    notice_confirmed: int = 0
    # Company catalog as last fetched, and what this computer installed from it:
    # "<kind>:<ref_id>" → {"local_id", "hash", "name", "installed_at"}.
    catalog: list[dict[str, Any]] = field(default_factory=list)
    catalog_installed: dict[str, dict[str, Any]] = field(default_factory=dict)
    catalog_error: str = ""
    # Key the local gateway provider uses to reach this instance's relay.
    relay_secret: str = ""
    # Conversation (thread) id → registered work session and its call ticket.
    sessions: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The employee chose to follow this computer's running conversations on the
    # company web page (work mode, where the company allows it).
    live_share: bool = False

    @property
    def locked(self) -> bool:
        return self.status in ("locked", "upgrade_required")

    @property
    def notice_version(self) -> int:
        notice = (self.bundle or {}).get("notice") or {}
        return int(notice.get("version") or 0)

    @property
    def notice_pending(self) -> bool:
        """The company asks for a confirmation this computer has not given yet."""
        return bool(self.device_token) and self.notice_version > self.notice_confirmed


def state_path() -> Path:
    return mindpool_dir() / "client.json"


def load_state() -> ClientState:
    path = state_path()
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except (OSError, ValueError):
            data = {}
    known = {k: v for k, v in data.items() if k in ClientState.__dataclass_fields__}
    state = ClientState(**known)
    if not state.instance_id:
        state.instance_id = uuid.uuid4().hex
    if not state.relay_secret:
        state.relay_secret = "mpr_" + secrets.token_urlsafe(32)
    return state


def save_state(state: ClientState) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    payload = json.dumps(asdict(state), ensure_ascii=False, indent=2)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(payload)
    os.replace(tmp, path)


def public_view(state: ClientState, server_url: str) -> dict[str, Any]:
    """Status for the local dashboard; never includes the device token."""
    pending = state.pending or {}
    bundle = state.bundle or {}
    gw = bundle.get("gateway") or {}
    return {
        "role": load_settings().role or "work",
        "server_url": server_url,
        "server_locked": bool(os.environ.get("MINDPOOL_SERVER_URL")),
        "status": state.status if server_url else "unconfigured",
        "user": state.user,
        "device": state.device,
        "pending": {
            "user_code": pending.get("user_code", ""),
            "verification_url": (
                f"{server_url}{pending.get('verification_path', '')}" if pending else ""
            ),
            "expires_at": pending.get("expires_at", 0),
            "sso": bool(pending.get("sso")),
        }
        if pending
        else None,
        "policy": {
            "version": bundle.get("version", 0),
            "models": [m.get("id") for m in gw.get("models") or []],
            "default_model": bundle.get("default_model", ""),
            "daily_token_quota": bundle.get("daily_token_quota", 0),
            "record_level": bundle.get("record_level", ""),
            "lock_model_settings": bundle.get("lock_model_settings", True),
            "upload_records": bundle.get("upload_records", True),
            "own_keys": bool(bundle.get("own_keys")),
            "department": bundle.get("department", ""),
            "calls_per_minute": bundle.get("calls_per_minute", 0),
            # Where the department-level settings come from (servers from 1.11.0).
            "sources": bundle.get("sources") or {},
            "connectors": bundle.get("connectors"),
            "command_guard": bundle.get("command_guard", "warn"),
            # Work mode, from servers 1.11.0: faint name across pages, and a top strip.
            "watermark": bool(bundle.get("watermark", False)),
            "banner": bool(bundle.get("banner", False)),
            "banner_text": str(bundle.get("banner_text") or ""),
            # From servers 1.13.0: the employee may share running conversations to the web.
            "live_view": bool(bundle.get("live_view", False)),
        }
        if bundle
        else None,
        "notice": {
            "version": state.notice_version,
            "text": str(((bundle.get("notice") or {}).get("text")) or ""),
            "confirmed": state.notice_confirmed,
            "pending": state.notice_pending,
        }
        if bundle
        else None,
        "records_sent": state.records_sent,
        "catalog": [
            {
                **{
                    k: i.get(k)
                    for k in (
                        "kind",
                        "ref_id",
                        "name",
                        "description",
                        "required",
                        "note",
                        "size",
                        "stage",
                    )
                },
                "installed": f"{i.get('kind')}:{i.get('ref_id')}" in state.catalog_installed,
                "up_to_date": (
                    state.catalog_installed.get(f"{i.get('kind')}:{i.get('ref_id')}") or {}
                ).get("hash")
                == i.get("hash"),
            }
            for i in state.catalog
        ],
        "catalog_error": state.catalog_error,
        "last_sync_at": state.last_sync_at,
        "last_error": state.last_error,
        "events_sent": state.events_sent,
    }
