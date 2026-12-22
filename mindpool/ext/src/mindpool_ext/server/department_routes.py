"""Departments: admin settings, quota alerts, and what a department's manager sees."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from octop.api.deps import current_user
from octop.infra.errors import ErrorCode, OctopError

from .access import admin_user
from .alerts import AlertSettings, send_robot
from .changes import note
from .departments import CompanyQuota, Department, DepartmentConfig, PersonException
from .policy import DEFAULT_NOTICE, OLD_DEFAULT_NOTICES, connector_kinds, server_chat_models
from .routes import page, people_overview, profile_for
from .runtime import ServerRuntime

admin = APIRouter(prefix="/api/mindpool/admin", tags=["mindpool"])
team = APIRouter(prefix="/api/mindpool/team", tags=["mindpool"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


# ── Admin ────────────────────────────────────────────────────────────────────


def _department_view(rt: ServerRuntime, d: Department) -> dict[str, Any]:
    return {
        "group_id": d.group_id,
        "name": d.name,
        "members": len(rt.departments.members(d.group_id)),
        "used_this_month": rt.store.department_tokens_since(d.group_id, rt.month_start()),
        "config": d.config.model_dump(),
    }


def _departments_view(rt: ServerRuntime) -> dict[str, Any]:
    return {
        "departments": [_department_view(rt, d) for d in rt.departments.all()],
        "company": {
            "monthly_token_quota": rt.company_quota().monthly_token_quota,
            "used_this_month": rt.store.company_tokens_since(rt.month_start()),
        },
        "users": [
            {"id": u.id, "label": rt.user_label(u.id)} for u in rt.server.services.user_repo.list()
        ],
        "available_models": [
            {"provider": m["provider_name"], "model": m["model"], "name": m.get("name")}
            for m in server_chat_models(rt.provider_rows())
        ],
        "connector_kinds": connector_kinds(),
    }


@admin.get("/departments", summary="Departments (user groups) with their own settings")
async def admin_departments(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    return _departments_view(_rt(request))


@admin.put("/company-quota", summary="Change the company's total monthly quota")
async def admin_put_company_quota(
    body: CompanyQuota, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    rt.store.put_policy(body.model_dump(), int(user.id), name="company")
    return _departments_view(rt)


@admin.get("/admin-log", summary="Who changed what on this server, newest first")
async def admin_operations(
    request: Request,
    user_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
    _: Any = Depends(admin_user),
) -> dict[str, Any]:
    lim, off = page(limit, offset)
    return _rt(request).admin_log.list(lim, off, user_id)


class OrderBody(BaseModel):
    group_ids: list[str] = Field(
        max_length=500, description="First department wins for people in several."
    )


@admin.put("/departments/order", summary="Which department wins for people in several")
async def admin_department_order(
    body: OrderBody, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    known = {d.group_id for d in rt.departments.all()}
    rt.departments.store.set_order([g for g in body.group_ids if g in known], int(user.id))
    note("order", "、".join(d.name for d in rt.departments.all()))
    return _departments_view(rt)


def _ask_again_for_managers(rt: ServerRuntime, user_id: int) -> None:
    """Managers can now read work records: tell everyone and have them confirm again."""
    policy, _ = rt.policy()
    if policy.notice_text in OLD_DEFAULT_NOTICES:
        policy.notice_text = DEFAULT_NOTICE
    policy.notice_version += 1
    rt.store.put_policy(policy.model_dump(), user_id)


@admin.put("/departments/{group_id}", summary="Change one department's settings")
async def admin_put_department(
    group_id: str,
    body: DepartmentConfig,
    request: Request,
    user: Any = Depends(admin_user),
) -> dict[str, Any]:
    rt = _rt(request)
    before = rt.departments.all()
    if group_id not in {d.group_id for d in before}:
        raise HTTPException(404, "no such user group")
    rt.departments.store.put(group_id, body, int(user.id))
    if body.managers and not any(d.config.managers for d in before):
        _ask_again_for_managers(rt, int(user.id))
    return _departments_view(rt)


def _exceptions_view(rt: ServerRuntime) -> list[dict[str, Any]]:
    today = rt.today()
    return [
        {
            "user_id": uid,
            "label": rt.user_label(uid),
            "active": exc.active(today),
            **exc.model_dump(exclude_none=True),
        }
        for uid, exc in sorted(rt.departments.store.exceptions().items())
    ]


@admin.get("/exceptions", summary="People with their own settings, over their departments")
async def admin_exceptions(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    return {"exceptions": _exceptions_view(_rt(request))}


@admin.put("/exceptions/{user_id}", summary="Give one person their own settings")
async def admin_put_exception(
    user_id: int, body: PersonException, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    if rt.server.services.user_repo.get(user_id) is None:
        raise HTTPException(404, "no such user")
    rt.departments.store.put_exception(user_id, body, int(user.id))
    return {"exceptions": _exceptions_view(rt)}


@admin.delete("/exceptions/{user_id}", summary="Remove a person's own settings")
async def admin_drop_exception(
    user_id: int, request: Request, _: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    if not rt.departments.store.drop_exception(user_id):
        raise HTTPException(404, "no exception for this person")
    return {"exceptions": _exceptions_view(rt)}


def effective_view(rt: ServerRuntime, user_id: int, mode: str) -> dict[str, Any]:
    """What applies to one person, and where each setting comes from."""
    policy, version, dept, sources = rt.explain_policy(user_id, mode)
    return {
        "user_id": user_id,
        "label": rt.user_label(user_id),
        "mode": mode,
        "version": version,
        "department": dept.name if dept else "",
        "values": {
            "models": [m.id for m in policy.models],
            "default_model": policy.default_model,
            "daily_token_quota": policy.daily_token_quota,
            "calls_per_minute": policy.calls_per_minute,
            "approval_tools": policy.approval_tools,
            "connector_access": policy.connector_access,
            "connectors": policy.connectors,
        },
        "sources": sources,
    }


@admin.get("/people/{user_id}/effective", summary="What applies to one person, and from where")
async def admin_effective(
    user_id: int, request: Request, mode: str = "work", _: Any = Depends(admin_user)
) -> dict[str, Any]:
    if mode not in ("work", "personal"):
        raise HTTPException(400, "mode is work or personal")
    return effective_view(_rt(request), user_id, mode)


@admin.get("/alerts", summary="Quota alerts and where they are sent")
async def admin_alerts(request: Request, _: Any = Depends(admin_user)) -> dict[str, Any]:
    rt = _rt(request)
    return {"settings": rt.alerts.public_settings(), "alerts": rt.alerts.list()}


@admin.put("/alerts", summary="Change where quota alerts are sent")
async def admin_put_alerts(
    body: AlertSettings, request: Request, user: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    try:
        rt.alerts.save_settings(body, int(user.id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return rt.alerts.public_settings()


@admin.post("/alerts/robots/{robot_id}/test", summary="Send a test message to a chat robot")
async def admin_test_robot(
    robot_id: str, request: Request, _: Any = Depends(admin_user)
) -> dict[str, Any]:
    rt = _rt(request)
    robot = next((r for r in rt.alerts.settings().robots if r.id == robot_id), None)
    if robot is None:
        raise HTTPException(404, "no such robot")
    error = await send_robot(rt.http(), robot, "【Mindpool】测试消息：额度告警会发到这里")
    return {"ok": not error, "error": error}


# ── A department's manager ───────────────────────────────────────────────────


def _scope(rt: ServerRuntime, user: Any) -> set[int]:
    if not rt.departments.managed_by(int(user.id)):
        raise OctopError(ErrorCode.FORBIDDEN, "you do not manage a department", status=403)
    return rt.departments.people_managed_by(int(user.id))


@team.get("/pages", summary="Which optional pages the signed-in person has")
async def my_pages(request: Request, user: Any = Depends(current_user)) -> dict[str, bool]:
    rt = _rt(request)
    return {
        "team": bool(rt.departments.managed_by(int(user.id))),
        "twin": rt.twins.settings().enabled,
        "admin": bool(rt.access.of(rt.access.account(user))),
    }


@team.get("", summary="Departments I manage; empty for everyone else")
async def my_team(request: Request, user: Any = Depends(current_user)) -> dict[str, Any]:
    rt = _rt(request)
    out = []
    for d in rt.departments.managed_by(int(user.id)):
        out.append(
            {
                "group_id": d.group_id,
                "name": d.name,
                "monthly_token_quota": d.config.monthly_token_quota,
                "used_this_month": rt.store.department_tokens_since(d.group_id, rt.month_start()),
                "members": sorted(
                    (
                        {"id": uid, "label": rt.user_label(uid)}
                        for uid in rt.departments.members(d.group_id)
                    ),
                    key=lambda m: str(m["label"]),
                ),
            }
        )
    return {"departments": out}


@team.get("/records", summary="Work-mode records of my departments (the view is logged)")
async def team_records(
    request: Request,
    user_id: int | None = None,
    project: str = "",
    q: str = "",
    limit: int = 50,
    offset: int = 0,
    user: Any = Depends(current_user),
) -> list[dict[str, Any]]:
    rt = _rt(request)
    people = _scope(rt, user)
    if user_id is not None:
        people &= {user_id}
    lim, off = page(limit, offset)
    rows = rt.store.list_records(
        user_ids=people, mode="work", project=project, q=q, limit=lim, offset=off
    )
    rt.store.log_record_view(
        viewer_id=int(user.id), owner_id=user_id or 0, record_id="", action="team_list"
    )
    labels = {uid: rt.user_label(uid) for uid in {int(r["user_id"]) for r in rows}}
    for r in rows:
        r["user_label"] = labels[int(r["user_id"])]
    return rows


@team.get("/records/{record_id:path}", summary="One record of my departments (the view is logged)")
async def team_record(
    record_id: str, request: Request, user: Any = Depends(current_user)
) -> dict[str, Any]:
    rt = _rt(request)
    people = _scope(rt, user)
    rec = rt.store.get_record(record_id)
    if rec is None or rec["user_id"] not in people or rec["mode"] != "work":
        raise OctopError(ErrorCode.NOT_FOUND, "record not found", status=404)
    rt.store.log_record_view(
        viewer_id=int(user.id), owner_id=rec["user_id"], record_id=record_id, action="open"
    )
    rec["user_label"] = rt.user_label(rec["user_id"])
    return rec


@team.get("/profiles", summary="My departments' work at a glance (the view is logged)")
async def team_profiles(
    request: Request, days: int = 30, user: Any = Depends(current_user)
) -> dict[str, Any]:
    rt = _rt(request)
    out = people_overview(rt, days, user_ids=_scope(rt, user))
    rt.store.log_record_view(
        viewer_id=int(user.id), owner_id=0, record_id="", action="team_profiles"
    )
    return out


@team.get("/profiles/{user_id}", summary="One member's work profile (the view is logged)")
async def team_profile(
    user_id: int, request: Request, days: int = 30, user: Any = Depends(current_user)
) -> dict[str, Any]:
    rt = _rt(request)
    if user_id not in _scope(rt, user):
        raise OctopError(ErrorCode.NOT_FOUND, "not a member of your departments", status=404)
    rt.store.log_record_view(
        viewer_id=int(user.id), owner_id=user_id, record_id="", action="profile"
    )
    return profile_for(rt, user_id, days, mode="work")
