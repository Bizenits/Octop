"""The admin operation log: who changed what on this server, and when.

A middleware records every successful change under ``/api/mindpool/admin/``,
so an endpoint added later is covered without doing anything. What changed is
added where it is saved, see changes.py. People are stored as ids only.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from starlette.requests import Request
from starlette.responses import Response

from octop.infra.utils.ulid import new_ulid

from .changes import GROUPS, PEOPLE, collected
from .store import now

logger = logging.getLogger(__name__)

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_admin_log (
        id      TEXT PRIMARY KEY,
        ts      BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        action  TEXT NOT NULL,
        target  TEXT NOT NULL,
        changes TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_admin_log_ts ON mindpool_admin_log(ts)",
)

ADMIN_PREFIX = "/api/mindpool/admin"


def setting_defaults(name: str) -> dict[str, Any]:
    """What a settings page shows before it is first saved."""
    from .access import DutySettings, MfaSettings
    from .alerts import AlertSettings
    from .analysis import AnalysisSettings
    from .blobstore import StorageSettings
    from .company_knowledge import KnowledgeSettings
    from .departments import CompanyQuota
    from .dlp import DlpSettings
    from .ops import OpsSettings
    from .orgsync import FileDirectory, OrgSyncSettings
    from .policy import PersonalPolicy, WorkPolicy
    from .spotcheck import SpotCheckSettings
    from .twins import TwinSettings

    models: dict[str, Any] = {
        "default": WorkPolicy,
        "personal": PersonalPolicy,
        "alerts": AlertSettings,
        "analysis": AnalysisSettings,
        "knowledge": KnowledgeSettings,
        "twins": TwinSettings,
        "company": CompanyQuota,
        "spotcheck": SpotCheckSettings,
        "duties": DutySettings,
        "admin_mfa": MfaSettings,
        "orgsync": OrgSyncSettings,
        "orgsync_file": FileDirectory,
        "ops": OpsSettings,
        "storage": StorageSettings,
    }
    if name == "storage_previous":
        return {"items": []}
    if name == "dlp":  # cannot be empty while on; saved when the server first starts
        return DlpSettings.model_construct().model_dump()
    defaults: dict[str, Any] = models[name]().model_dump()
    return defaults


class AdminLog:
    def __init__(self, rt: Any) -> None:
        self._rt = rt
        self._db = rt.server.services.db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def add(
        self, user_id: int, action: str, target: dict[str, Any], changes: list[dict[str, Any]]
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_admin_log(id, ts, user_id, action, target, changes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    new_ulid(),
                    now(),
                    user_id,
                    action,
                    json.dumps(target, ensure_ascii=False),
                    json.dumps(changes, ensure_ascii=False),
                ),
            )

    def list(self, limit: int = 50, offset: int = 0, user_id: int | None = None) -> dict[str, Any]:
        where, args = ("WHERE user_id = ?", (user_id,)) if user_id is not None else ("", ())
        with self._db.connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS n FROM mindpool_admin_log {where}", args
            ).fetchone()
            rows = conn.execute(
                f"SELECT * FROM mindpool_admin_log {where} ORDER BY ts DESC, id DESC "
                "LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ).fetchall()
            people = conn.execute("SELECT DISTINCT user_id FROM mindpool_admin_log").fetchall()
        labels = _Labels(self._rt)
        return {
            "total": int(dict(total)["n"]),
            "rows": [self._view(dict(r), labels) for r in rows],
            "people": [
                {"id": uid, "label": labels.user(uid)}
                for uid in sorted(int(dict(p)["user_id"]) for p in people)
            ],
        }

    def _view(self, row: dict[str, Any], labels: _Labels) -> dict[str, Any]:
        return {
            "id": row["id"],
            "ts": int(row["ts"]),
            "user_label": labels.user(int(row["user_id"])),
            "action": row["action"],
            "target": labels.target(json.loads(row["target"])),
            "changes": labels.changes(json.loads(row["changes"])),
        }

    def labels(self) -> _Labels:
        return _Labels(self._rt)


class _Labels:
    """Names for the ids in the log, looked up once per page."""

    def __init__(self, rt: Any) -> None:
        self._rt = rt
        self._users: dict[int, str] = {}
        self._groups: dict[str, str] | None = None

    def user(self, user_id: int) -> str:
        if user_id not in self._users:
            self._users[user_id] = self._rt.user_label(user_id)
        return self._users[user_id]

    def people(self, value: Any) -> Any:
        if isinstance(value, list):
            return "、".join(self.user(int(v)) for v in value)
        return self.user(value) if isinstance(value, int) and value > 0 else ""

    def group(self, group_id: str) -> str:
        if self._groups is None:
            self._groups = {d.group_id: d.name for d in self._rt.departments.all()}
        return self._groups.get(group_id, group_id)

    def groups(self, value: Any) -> Any:
        return [self.group(str(v)) for v in value] if isinstance(value, list) else value

    def changes(self, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for c in found:
            name = c["field"].rsplit(".", 1)[-1]
            if name in PEOPLE:
                c["before"], c["after"] = self.people(c["before"]), self.people(c["after"])
            elif name in GROUPS:
                c["before"], c["after"] = self.groups(c["before"]), self.groups(c["after"])
        return found

    def target(self, params: dict[str, Any]) -> str:
        out = []
        for key, value in params.items():
            if key == "user_id":
                out.append(self.user(int(value)))
            elif key == "group_id":
                out.append(self.group(str(value)))
            elif key == "kid":
                titles = self._rt.knowledge_log.titles({str(value)})
                out.append(titles.get(str(value), str(value)))
            elif key == "event_id":
                event = self._rt.dlp.get(str(value))
                out.append(f"{event['user_label']} · {event['rule_name']}" if event else str(value))
            elif key == "check_id":
                check = self._rt.spot_checks.get(str(value))
                out.append(check["month"] if check else str(value))
            elif key == "item_id":
                continue  # the month says enough
            elif key == "device_id":
                device = self._rt.store.get_device(str(value))
                name = f"{self.user(device.user_id)} · {device.name}" if device else str(value)
                out.append(name)
            else:
                out.append(str(value))
        return " / ".join(out)


def install_admin_log(app: Any, rt: Any) -> None:
    @app.middleware("http")  # type: ignore[untyped-decorator]
    async def _log_admin_changes(request: Request, call_next: Any) -> Response:
        path = request.url.path
        if request.method in ("GET", "HEAD", "OPTIONS") or not path.startswith(ADMIN_PREFIX + "/"):
            response: Response = await call_next(request)
            return response
        with collected() as changes:
            response = await call_next(request)
        user = getattr(request.state, "octop_user", None)
        if response.status_code < 400 and user is not None:
            route = getattr(request.scope.get("route"), "path", path)
            action = f"{request.method} {route.removeprefix(ADMIN_PREFIX)}"
            try:
                rt.admin_log.add(
                    int(user.id), action, dict(request.scope.get("path_params") or {}), changes
                )
            except Exception:
                # The change is already saved; failing the request would hide that.
                logger.exception("mindpool admin log: could not record %s", action)
        return response
