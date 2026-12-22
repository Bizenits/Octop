"""Who may do what on the admin pages: separated duties, and a second factor.

With separation off every Octop admin may do everything, as before. With it on
there are three duties and nobody holds two:

- system:   computers, policies, releases, content rules, data deletion
- audit:    work records, logs, content-check appeals, spot checks
- business: departments, quotas, skills, knowledge, profiles, twins

Only ``system`` people are Octop admins; an Octop admin could reach every
Octop page, so audit and business people must not be one. While separation is
on, a change of duties takes two people with different duties, and an Octop
admin cannot reset or change the accounts of the other two duties.

This separates the web pages and the API. Whoever runs the server itself can
still read its database and backups.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
from collections.abc import Callable
from typing import Any, Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from starlette.responses import JSONResponse, Response

from octop.api.deps import current_user

from .changes import note_changes
from .store import now

logger = logging.getLogger(__name__)

Duty = Literal["system", "audit", "business"]
DUTIES: tuple[Duty, ...] = ("system", "audit", "business")
DUTY_NAMES = {"system": "系统管理员", "audit": "安全审计员", "business": "业务管理员"}
OFF_SWITCH = "MINDPOOL_DUTIES_OFF"

_S, _A, _B = "system", "audit", "business"
# Every route under /api/mindpool/admin and who may call it; tests check that
# none is missing, and a missing one is refused.
ROUTES: dict[str, set[str]] = {
    "GET /access": {_S, _A, _B},
    "PUT /access/mfa": {_S},
    "PUT /access/duties": {_S, _A, _B},
    "POST /access/duties/confirm": {_S, _A, _B},
    "DELETE /access/duties/proposal": {_S, _A, _B},
    "GET /devices": {_S, _A, _B},
    "POST /devices/{device_id}/revoke": {_S},
    "GET /policy": {_S},
    "PUT /policy": {_S},
    "GET /policy/personal": {_S},
    "PUT /policy/personal": {_S},
    "GET /usage": {_S, _A, _B},
    "GET /sessions": {_S, _A},
    "GET /events": {_A},
    "GET /privacy": {_S},
    "GET /privacy/{user_id}": {_S},
    "POST /privacy/{user_id}/erase": {_S},
    "GET /releases": {_S},
    "POST /releases": {_S},
    "PATCH /releases/{version}": {_S},
    "DELETE /releases/{version}": {_S},
    "POST /releases/{version}/assets/{platform}/upload": {_S},
    "PUT /releases/{version}/assets/{platform}/link": {_S},
    "DELETE /releases/{version}/assets/{platform}": {_S},
    "GET /dlp": {_S, _A},
    "PUT /dlp": {_S},
    "POST /dlp/test": {_S},
    "GET /dlp/events": {_A},
    "POST /dlp/events/{event_id}/decide": {_A},
    "GET /records": {_A},
    "GET /records/{record_id:path}": {_A},
    "GET /record-views": {_A},
    "GET /consents": {_A},
    "GET /admin-log": {_A},
    "GET /audit": {_A},
    "GET /knowledge-access/log": {_A},
    "GET /spot-checks": {_A},
    "POST /spot-checks": {_A},
    "PUT /spot-checks/settings": {_A},
    "GET /spot-checks/{check_id}": {_A},
    "GET /spot-checks/{check_id}/report": {_A},
    "PUT /spot-checks/{check_id}/items/{item_id}": {_A},
    "GET /departments": {_B},
    "PUT /departments/order": {_B},
    "PUT /departments/{group_id}": {_B},
    "PUT /company-quota": {_B},
    "GET /exceptions": {_B},
    "PUT /exceptions/{user_id}": {_B},
    "DELETE /exceptions/{user_id}": {_B},
    "GET /people/{user_id}/effective": {_B, _S},
    "GET /alerts": {_B},
    "PUT /alerts": {_B},
    "POST /alerts/robots/{robot_id}/test": {_B},
    "GET /analysis": {_B},
    "PUT /analysis": {_B},
    "POST /analysis/run": {_B},
    "GET /knowledge": {_B},
    "PATCH /knowledge/{kid}": {_B},
    "GET /knowledge/export": {_B},
    "GET /knowledge-access": {_B},
    "PUT /knowledge-access": {_B},
    "GET /profiles": {_B},
    "GET /profiles/{user_id}": {_B},
    "GET /catalog": {_B},
    "PUT /catalog/{kind}/{ref_id}": {_B},
    "DELETE /catalog/{kind}/{ref_id}": {_B},
    "GET /twins": {_B},
    "PUT /twins/settings": {_B},
    "GET /twins/{user_id}": {_B},
    "POST /twins/{user_id}/share": {_B},
    "POST /twins/{user_id}/handover": {_B},
    "GET /org": {_S},
    "PUT /org": {_S},
    "POST /org/file": {_S},
    "POST /org/run": {_S},
    "GET /leavers": {_S, _B},
    "POST /leavers/{user_id}/offboard": {_S},
    "POST /leavers/{user_id}/keep": {_S},
    "GET /health": {_S, _A},
    "GET /versions": {_S, _A, _B},
    "GET /overview": {_S, _A, _B},
    "GET /ops": {_B},
    "PUT /ops": {_B},
    "GET /feedback": {_B},
    "POST /feedback/{fid}": {_B},
    "GET /catalog/{kind}/{ref_id}/quality": {_B},
    "PUT /catalog/{kind}/{ref_id}/stage": {_B},
    "PUT /catalog/{kind}/{ref_id}/cases": {_B},
    "POST /catalog/{kind}/{ref_id}/eval": {_B},
    "GET /skill-submissions": {_B},
    "GET /skill-submissions/{sid}": {_B},
    "POST /skill-submissions/{sid}/approve": {_B},
    "POST /skill-submissions/{sid}/reject": {_B},
    "GET /archives": {_A},
    "GET /archives/{aid}/files/{n}": {_A},
    "GET /jobs": {_B},
    "POST /jobs": {_B},
    "PUT /jobs/{jid}": {_B},
    "DELETE /jobs/{jid}": {_B},
    "POST /jobs/{jid}/run": {_B},
    "GET /jobs/{jid}/runs": {_B},
    "GET /doc-sources": {_B},
    "POST /doc-sources": {_B},
    "PUT /doc-sources/{sid}": {_B},
    "POST /doc-sources/{sid}/delete": {_B},
    "POST /doc-sources/{sid}/sync": {_B},
    "GET /storage": {_S},
    "PUT /storage": {_S},
    "POST /storage/migrate": {_S},
    "GET /cluster": {_S, _A},
}


class DutySettings(BaseModel):
    enabled: bool = Field(default=False, description="Split the admin pages into three duties.")
    system: list[int] = Field(default_factory=list, max_length=100)
    audit: list[int] = Field(default_factory=list, max_length=100)
    business: list[int] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _separate(self) -> DutySettings:
        if not self.enabled:
            return self
        people = [u for d in DUTIES for u in getattr(self, d)]
        if any(not getattr(self, d) for d in DUTIES):
            raise ValueError("每种职责至少选一个人")
        if len(set(people)) != len(people):
            raise ValueError("一个人不能有两种职责")
        return self


class DutyProposal(BaseModel):
    """A change waiting for someone with another duty."""

    duties: DutySettings | None = None
    by: int = 0
    ts: int = 0


class MfaSettings(BaseModel):
    require: bool = Field(
        default=False,
        description="Admins who sign in with a local password must have two-step verification.",
    )


class AccessError(Exception):
    pass


class Access:
    def __init__(self, rt: Any) -> None:
        self._rt = rt

    # duties
    def duties(self) -> DutySettings:
        body, _ = self._rt.store.get_policy("duties")
        s = DutySettings.model_validate(body) if body else DutySettings()
        if s.enabled and os.environ.get(OFF_SWITCH) == "1":
            return s.model_copy(update={"enabled": False})
        return s

    def of(self, user: Any) -> set[str]:
        """The duties of a signed-in user."""
        s = self.duties()
        if not s.enabled:
            return set(DUTIES) if user.is_admin else set()
        # An Octop admin can only be a system admin, and only they can.
        return {d for d in DUTIES if user.id in getattr(s, d) and user.is_admin == (d == "system")}

    def _check_people(self, s: DutySettings) -> None:
        for duty in DUTIES:
            for uid in getattr(s, duty):
                row = self._rt.server.services.user_repo.get(uid)
                if row is None or row.disabled:
                    raise AccessError("选中的人里有已停用或不存在的账号")
                name = self._rt.user_label(uid)
                if (row.role == "admin") != (duty == "system"):
                    raise AccessError(
                        f"{name} 不是 Octop 管理员，不能做系统管理员"
                        if duty == "system"
                        else f"{name} 是 Octop 管理员，先在“用户”页改成普通用户，再设为{DUTY_NAMES[duty]}"
                    )

    def save_duties(self, body: DutySettings, user: Any) -> bool:
        """Save, or put up for confirmation; returns whether it applies already."""
        if body.enabled:
            self._check_people(body)
        if not self.duties().enabled:
            if body.enabled and user.id not in body.system:
                raise AccessError("开启的人要留在系统管理员里，否则自己会失去权限")
            self._apply(body, int(user.id))
            return True
        note_changes(self.duties().model_dump(), body.model_dump())
        proposal = DutyProposal(duties=body, by=int(user.id), ts=now())
        self._rt.store.put_policy(proposal.model_dump(), int(user.id), name="duties_proposal")
        return False

    def proposal(self) -> DutyProposal | None:
        body, _ = self._rt.store.get_policy("duties_proposal")
        found = DutyProposal.model_validate(body) if body else None
        return found if found is not None and found.duties is not None else None

    def confirm(self, user: Any, ts: int) -> None:
        p = self.proposal()
        if p is None or p.duties is None or p.ts != ts:
            raise AccessError("这项变更已经处理过或被改过，请刷新")
        s = self.duties()
        held = {d for d in DUTIES if p.by in getattr(s, d)}
        if p.by == user.id or held & self.of(user):
            raise AccessError("要由另一种职责的人确认")
        if p.duties.enabled:
            self._check_people(p.duties)
        self._apply(p.duties, int(user.id))

    def withdraw(self, user_id: int) -> None:
        self._rt.store.put_policy(DutyProposal().model_dump(), user_id, name="duties_proposal")

    def _apply(self, s: DutySettings, user_id: int) -> None:
        self._rt.store.put_policy(s.model_dump(), user_id, name="duties")
        self.withdraw(user_id)

    def protected_accounts(self) -> set[int]:
        """Accounts an Octop admin may not touch while duties are separated."""
        s = self.duties()
        return set(s.audit) | set(s.business) if s.enabled else set()

    # second factor
    def mfa(self) -> MfaSettings:
        body, _ = self._rt.store.get_policy("admin_mfa")
        return MfaSettings.model_validate(body) if body else MfaSettings()

    def has_mfa(self, user_id: int) -> bool:
        from octop.infra.auth.mfa import MfaService

        return bool(MfaService(self._rt.server.services).has_verified_factor(user_id))

    def account(self, user: Any) -> Any:
        """The signed-in user with their real role; see ``_require_mfa_upstream``."""
        row = self._rt.server.services.user_repo.get(user.id)
        if row is None or row.role == user.role:
            return user
        return dataclasses.replace(user, role=row.role)

    def _is_admin_account(self, user: Any) -> bool:
        s = self.duties()
        return user.is_admin or (s.enabled and user.id in {*s.audit, *s.business})

    def lacks_mfa(self, user: Any) -> bool:
        """An admin account with a local password and no second factor, when one is required.

        Accounts without a local password sign in through the company's own
        sign-in, which has its own second factor.
        """
        if not self._is_admin_account(user) or not self.mfa().require:
            return False
        row = self._rt.server.services.user_repo.get(user.id)
        return row is not None and bool(row.password_hash) and not self.has_mfa(user.id)

    def save_mfa(self, body: MfaSettings, user: Any) -> None:
        if body.require and not self.has_mfa(user.id):
            raise AccessError("请先给自己的账号开启两步验证，再要求其他管理员开启")
        self._rt.store.put_policy(body.model_dump(), int(user.id), name="admin_mfa")

    def view(self, user: Any) -> dict[str, Any]:
        p = self.proposal()
        s = self.duties()
        ids = {u for d in DUTIES for u in getattr(s, d)}
        rows = self._rt.server.services.user_repo.list()
        return {
            "mine": sorted(self.of(user)),
            "duties": s.model_dump(),
            "proposal": {**p.model_dump(), "by_label": self._rt.user_label(p.by)} if p else None,
            "mfa": self.mfa().model_dump(),
            "people": [
                {
                    "id": r.id,
                    "label": self._rt.user_label(r.id),
                    "admin": r.role == "admin",
                    # Only for people who matter here: is their account protected?
                    "mfa": self.has_mfa(r.id) if r.role == "admin" or r.id in ids else None,
                    "local": bool(r.password_hash),
                }
                for r in rows
            ],
        }


NEEDS_MFA = "公司要求管理员开启两步验证：点右上角头像 → 账户安全，开启后就能使用管理功能"


async def admin_user(request: Request, user: Any = Depends(current_user)) -> Any:
    """Dependency of every admin route: the person holds a duty this route needs."""
    access: Access = request.app.state.mindpool_server.access
    if access.lacks_mfa(access.account(user)):
        raise HTTPException(403, NEEDS_MFA)
    from .admin_log import ADMIN_PREFIX

    path = str(getattr(request.scope.get("route"), "path", ""))
    allowed = ROUTES.get(f"{request.method} {path.removeprefix(ADMIN_PREFIX)}", set())
    held = access.of(user)
    if not held & allowed:
        if held:
            names = "、".join(DUTY_NAMES[d] for d in DUTIES if d in allowed)
            raise HTTPException(403, f"三权分立已开启，这项操作由{names}负责")
        raise HTTPException(403, "需要管理员权限")
    return user


# ── Octop's own admin pages ──────────────────────────────────────────────────

_ACCOUNT = re.compile(r"^/api/users/(\d+)(?:/|$)")
_ACCOUNT_REFUSED = (
    "三权分立已开启：不能修改、停用或重置安全审计员和业务管理员的账号。"
    "要调整，先在“入网管理 → 权限与安全”里变更职责"
)


def install_access(app: Any, rt: Any) -> None:
    """Apply both rules to Octop's own pages, without touching its files."""
    _require_mfa_upstream(rt)

    @app.middleware("http")  # type: ignore[untyped-decorator]
    async def _protect_accounts(request: Request, call_next: Callable[..., Any]) -> Response:
        path = request.url.path
        if request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith("/api/users/"):
            targets: set[int] = set()
            if (m := _ACCOUNT.match(path)) is not None:
                targets = {int(m.group(1))}
            elif path.rstrip("/") == "/api/users/batch":
                try:
                    ids = json.loads(await request.body()).get("user_ids") or []
                    targets = {int(i) for i in ids}
                except (ValueError, TypeError, AttributeError):
                    targets = set()  # Octop refuses the body itself
            if targets & rt.access.protected_accounts():
                return JSONResponse(
                    status_code=403,
                    content={"error": {"code": "FORBIDDEN", "message": _ACCOUNT_REFUSED}},
                )
        response: Response = await call_next(request)
        return response


_active: Any = None


def _require_mfa_upstream(rt: Any) -> None:
    """An admin who still lacks the required second factor is an ordinary user.

    Octop decides on every page by the signed-in user's role. The sign-in
    middleware looks this function up when a request arrives, so replacing it
    covers all of Octop's admin routes; the account pages stay usable, so the
    admin can turn two-step verification on.
    """
    global _active
    first = _active is None
    _active = rt
    if not first:
        return
    from octop.api.middleware import jwt_auth

    original = jwt_auth.authenticate_request

    def authenticate_request(request: Any, server: Any) -> Any:
        user = original(request, server)
        if user.is_admin and _active.access.lacks_mfa(user):
            return dataclasses.replace(user, role="user", permissions=[])
        return user

    jwt_auth.authenticate_request = authenticate_request
