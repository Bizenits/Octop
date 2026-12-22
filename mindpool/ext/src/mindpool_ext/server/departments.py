"""Departments: Octop user groups with their own policy, budget and managers.

A department only stores what differs from the company policy. A person in
several groups gets each setting from the first group, in the order the admin
sorted them, that sets it; the first group is also the one whose monthly budget
their usage counts against. How much work records keep stays company-wide.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from .changes import note_changes
from .policy import ModelRoute, WorkPolicy
from .store import now

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mindpool_departments (
        user_group_id       TEXT PRIMARY KEY,
        priority            BIGINT NOT NULL DEFAULT 1000000,
        managers            TEXT NOT NULL DEFAULT '[]',
        monthly_token_quota BIGINT NOT NULL DEFAULT 0,
        work                TEXT NOT NULL DEFAULT '{}',
        personal            TEXT NOT NULL DEFAULT '{}',
        updated_at          BIGINT NOT NULL,
        updated_by          BIGINT NOT NULL DEFAULT 0
    )""",
)
UNSORTED = 1_000_000


class PolicyOverride(BaseModel):
    """What a department changes; ``None`` keeps the company setting."""

    models: list[ModelRoute] | None = Field(default=None, max_length=200)
    default_model: str | None = Field(default=None, max_length=200)
    daily_token_quota: int | None = Field(default=None, ge=0)
    approval_tools: list[str] | None = Field(default=None, max_length=100)
    connector_access: Literal["all", "listed"] | None = Field(
        default=None, description="Set together with ``connectors``; work mode only."
    )
    connectors: list[str] | None = Field(default=None, max_length=200)


class DepartmentConfig(BaseModel):
    managers: list[int] = Field(
        default_factory=list,
        max_length=50,
        description="People who may look at this department's records and profiles.",
    )
    monthly_token_quota: int = Field(
        default=0, ge=0, description="Tokens per calendar month for the whole department; 0 = none."
    )
    work: PolicyOverride = Field(default_factory=PolicyOverride)
    personal: PolicyOverride = Field(default_factory=PolicyOverride)


class CompanyQuota(BaseModel):
    monthly_token_quota: int = Field(
        default=0,
        ge=0,
        description="Tokens a month for the whole company, work and personal mode together; "
        "0 = no limit.",
    )


@dataclass(frozen=True)
class Department:
    group_id: str
    name: str
    priority: int
    config: DepartmentConfig


class DepartmentStore:
    def __init__(self, db: Any) -> None:
        self._db = db

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    def rows(self) -> dict[str, tuple[int, DepartmentConfig]]:
        with self._db.connect() as conn:
            found = conn.execute("SELECT * FROM mindpool_departments").fetchall()
        out = {}
        for r in found:
            d = dict(r)
            out[str(d["user_group_id"])] = (
                int(d["priority"]),
                DepartmentConfig(
                    managers=json.loads(d["managers"]),
                    monthly_token_quota=int(d["monthly_token_quota"]),
                    work=PolicyOverride.model_validate(json.loads(d["work"])),
                    personal=PolicyOverride.model_validate(json.loads(d["personal"])),
                ),
            )
        return out

    def put(self, group_id: str, config: DepartmentConfig, user_id: int) -> None:
        _, old = self.rows().get(group_id, (UNSORTED, DepartmentConfig()))
        values = (
            json.dumps(config.managers),
            config.monthly_token_quota,
            config.work.model_dump_json(exclude_none=True),
            config.personal.model_dump_json(exclude_none=True),
            now(),
            user_id,
            group_id,
        )
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_departments(user_group_id, updated_at) VALUES (?, ?) "
                "ON CONFLICT (user_group_id) DO NOTHING",
                (group_id, now()),
            )
            conn.execute(
                "UPDATE mindpool_departments SET managers = ?, monthly_token_quota = ?, work = ?, "
                "personal = ?, updated_at = ?, updated_by = ? WHERE user_group_id = ?",
                values,
            )
        note_changes(old.model_dump(), config.model_dump())

    def set_order(self, group_ids: list[str], user_id: int) -> None:
        ts = now()
        with self._db.transaction() as conn:
            for i, gid in enumerate(group_ids):
                conn.execute(
                    "INSERT INTO mindpool_departments(user_group_id, updated_at) VALUES (?, ?) "
                    "ON CONFLICT (user_group_id) DO NOTHING",
                    (gid, ts),
                )
                conn.execute(
                    "UPDATE mindpool_departments SET priority = ?, updated_at = ?, updated_by = ? "
                    "WHERE user_group_id = ?",
                    (i, ts, user_id, gid),
                )


def effective_policy(base: WorkPolicy, overrides: list[PolicyOverride]) -> WorkPolicy:
    """``base`` with each field replaced by the first override that sets it."""
    changes: dict[str, Any] = {}
    for o in overrides:
        for field in ("models", "default_model", "daily_token_quota", "approval_tools"):
            value = getattr(o, field)
            if value is not None:
                changes.setdefault(field, value)
        if o.connector_access is not None and "connector_access" not in changes:
            changes["connector_access"] = o.connector_access
            changes["connectors"] = o.connectors or []
    return base.model_copy(update=changes) if changes else base


class Departments:
    """User groups joined with their department settings."""

    def __init__(self, server: Any) -> None:
        self._repos = server.services.repos
        self.store = DepartmentStore(server.services.db)

    def all(self) -> list[Department]:
        """Every enabled user group, in the admin's order; unsorted ones last, by name."""
        rows = self.store.rows()
        out = []
        for g in self._repos.user_group_repo.list_all():
            if not g.enabled:
                continue
            priority, config = rows.get(g.user_group_id, (UNSORTED, DepartmentConfig()))
            out.append(Department(g.user_group_id, g.name, priority, config))
        out.sort(key=lambda d: (d.priority, d.name))
        return out

    def of_user(self, user_id: int) -> list[Department]:
        mine = self._repos.user_group_member_repo.group_ids_for_user(user_id)
        return [d for d in self.all() if d.group_id in mine] if mine else []

    def members(self, group_id: str) -> set[int]:
        return {int(u) for u in self._repos.user_group_member_repo.user_ids_for_group(group_id)}

    def managed_by(self, user_id: int) -> list[Department]:
        return [d for d in self.all() if user_id in d.config.managers]

    def people_managed_by(self, user_id: int) -> set[int]:
        people: set[int] = set()
        for d in self.managed_by(user_id):
            people |= self.members(d.group_id)
        return people
