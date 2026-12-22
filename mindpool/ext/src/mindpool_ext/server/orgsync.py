"""Organization sync: departments and people from the company directory.

A directory (LDAP, DingTalk, Feishu, WeCom, or an uploaded file) gives
departments and people. Departments become Octop user groups, which are what
Mindpool calls departments; people are matched to Octop accounts and put into
the groups of their departments. Only groups this sync created are changed;
groups an admin made by hand are left alone.

People who were in the directory and are gone, or are marked as left, become
leavers. The admin handles them in one step (see ``offboard``), or the sync does
it when the company chose so. A run that would make more than a set share of
people leavers handles nobody: an empty or broken answer from the directory
must not lock the company out.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from octop.infra.utils.ulid import new_ulid

from .store import now

logger = logging.getLogger(__name__)

SETTINGS_NAME = "orgsync"
FILE_NAME = "orgsync_file"
Source = Literal["file", "ldap", "dingtalk", "feishu", "wecom"]
SOURCES: tuple[str, ...] = ("file", "ldap", "dingtalk", "feishu", "wecom")
# Which sign-in provider (Octop's own SSO settings) each directory goes with.
SSO_KIND = {"ldap": "ldap", "dingtalk": "dingtalk", "feishu": "feishu", "wecom": "wecom"}
CHECK_EVERY = 600
MAX_DEPARTMENTS = 5000
MAX_PEOPLE = 50000

SCHEMA = (
    # What each directory entry became here, so renames and leavers are found.
    """CREATE TABLE IF NOT EXISTS mindpool_org_links (
        source      TEXT NOT NULL,
        kind        TEXT NOT NULL,
        external_id TEXT NOT NULL,
        local_id    TEXT NOT NULL,
        name        TEXT NOT NULL DEFAULT '',
        updated_at  BIGINT NOT NULL,
        PRIMARY KEY (source, kind, external_id)
    )""",
    """CREATE TABLE IF NOT EXISTS mindpool_org_runs (
        id          TEXT PRIMARY KEY,
        started_at  BIGINT NOT NULL,
        finished_at BIGINT NOT NULL DEFAULT 0,
        source      TEXT NOT NULL,
        dry_run     INTEGER NOT NULL DEFAULT 0,
        status      TEXT NOT NULL DEFAULT 'running',
        summary     TEXT NOT NULL DEFAULT '{}',
        error       TEXT NOT NULL DEFAULT '',
        started_by  BIGINT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mindpool_org_runs_started ON mindpool_org_runs(started_at)",
    # One row per person who left: found, then handled or kept.
    """CREATE TABLE IF NOT EXISTS mindpool_leavers (
        user_id      BIGINT PRIMARY KEY,
        reason       TEXT NOT NULL,
        found_at     BIGINT NOT NULL,
        status       TEXT NOT NULL DEFAULT 'pending',
        handled_at   BIGINT NOT NULL DEFAULT 0,
        handled_by   BIGINT NOT NULL DEFAULT 0,
        successor_id BIGINT NOT NULL DEFAULT 0,
        summary      TEXT NOT NULL DEFAULT '{}'
    )""",
)


class LdapSource(BaseModel):
    """People are read with the LDAP sign-in settings; these only say where to look."""

    user_base_dn: str = Field(default="", max_length=500, description="Empty: the sign-in base DN.")
    user_filter: str = Field(default="(objectClass=person)", max_length=500)
    department_attribute: str = Field(
        default="",
        max_length=80,
        description="Attribute holding the department name; empty: the entry's OU path.",
    )


class AppSource(BaseModel):
    """DingTalk, Feishu or WeCom app; empty means the one set up for sign-in."""

    app_id: str = Field(default="", max_length=200)
    app_secret: str = Field(
        default="", max_length=500, description="Write-only; empty keeps the saved one."
    )


class OrgSyncSettings(BaseModel):
    enabled: bool = Field(default=False, description="Sync on a schedule.")
    source: Source = "file"
    interval_hours: int = Field(default=24, ge=1, le=168)
    group_prefix: str = Field(
        default="",
        max_length=40,
        description="Put in front of the names of groups the sync creates.",
    )
    leavers: Literal["list", "handle"] = Field(
        default="list",
        description="list: show them to the admin; handle: also offboard them in the sync.",
    )
    max_leaver_percent: int = Field(
        default=20,
        ge=1,
        le=100,
        description="A run that finds more leavers than this share of people handles nobody.",
    )
    ldap: LdapSource = Field(default_factory=LdapSource)
    app: AppSource = Field(default_factory=AppSource)


# ── the directory ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class OrgDepartment:
    id: str
    name: str
    parent: str = ""


@dataclass(frozen=True)
class OrgPerson:
    id: str
    name: str = ""
    email: str = ""
    username: str = ""
    subjects: tuple[str, ...] = ()
    departments: tuple[str, ...] = ()
    active: bool = True
    manager: str = ""


@dataclass
class Directory:
    departments: list[OrgDepartment] = field(default_factory=list)
    people: list[OrgPerson] = field(default_factory=list)

    def paths(self) -> dict[str, str]:
        """Department id → full name, ``研发中心/后端组``; loops are cut."""
        by_id = {d.id: d for d in self.departments}
        out: dict[str, str] = {}
        for d in self.departments:
            names: list[str] = []
            seen: set[str] = set()
            cur: OrgDepartment | None = d
            while cur is not None and cur.id not in seen and len(names) < 20:
                seen.add(cur.id)
                names.append(cur.name.strip() or cur.id)
                cur = by_id.get(cur.parent) if cur.parent else None
            out[d.id] = "/".join(reversed(names))
        return out


class DirectoryError(Exception):
    """The directory could not be read; nothing was changed."""


class FileDirectory(BaseModel):
    """What an admin uploads: the same shape the other sources are turned into."""

    class Dept(BaseModel):
        id: str = Field(min_length=1, max_length=200)
        name: str = Field(min_length=1, max_length=200)
        parent: str = Field(default="", max_length=200)

    class Person(BaseModel):
        id: str = Field(min_length=1, max_length=200)
        name: str = Field(default="", max_length=200)
        email: str = Field(default="", max_length=320)
        username: str = Field(default="", max_length=200)
        departments: list[str] = Field(default_factory=list, max_length=50)
        active: bool = True
        manager: str = Field(default="", max_length=200)

    departments: list[Dept] = Field(default_factory=list, max_length=MAX_DEPARTMENTS)
    people: list[Person] = Field(default_factory=list, max_length=MAX_PEOPLE)

    def directory(self) -> Directory:
        return Directory(
            departments=[OrgDepartment(d.id, d.name, d.parent) for d in self.departments],
            people=[
                OrgPerson(
                    id=p.id,
                    name=p.name,
                    email=p.email,
                    username=p.username,
                    subjects=(p.id,),
                    departments=tuple(p.departments),
                    active=p.active,
                    manager=p.manager,
                )
                for p in self.people
            ],
        )


def _api_error(where: str, data: Any) -> DirectoryError:
    if isinstance(data, dict):
        msg = data.get("errmsg") or data.get("msg") or data.get("message") or ""
        code = data.get("errcode", data.get("code", ""))
        return DirectoryError(f"{where}：{msg or '返回了错误'}（{code}）")
    return DirectoryError(f"{where}：返回了无法识别的内容")


async def _json(resp: httpx.Response, where: str) -> Any:
    if resp.status_code >= 400:
        raise DirectoryError(f"{where}：HTTP {resp.status_code}")
    try:
        return resp.json()
    except ValueError as exc:
        raise DirectoryError(f"{where}：返回的不是 JSON") from exc


async def read_dingtalk(http: httpx.AsyncClient, app_id: str, secret: str) -> Directory:
    base = "https://oapi.dingtalk.com"
    data = await _json(
        await http.get(f"{base}/gettoken", params={"appkey": app_id, "appsecret": secret}),
        "钉钉取令牌",
    )
    token = data.get("access_token") if isinstance(data, dict) else None
    if not token:
        raise _api_error("钉钉取令牌", data)
    q = {"access_token": token}
    depts: dict[str, OrgDepartment] = {"1": OrgDepartment("1", "全公司")}
    todo = ["1"]
    while todo and len(depts) < MAX_DEPARTMENTS:
        parent = todo.pop()
        data = await _json(
            await http.post(
                f"{base}/topapi/v2/department/listsub", params=q, json={"dept_id": int(parent)}
            ),
            "钉钉读部门",
        )
        if data.get("errcode", 0) != 0:
            raise _api_error("钉钉读部门", data)
        for d in data.get("result") or []:
            did = str(d.get("dept_id"))
            if did not in depts:
                depts[did] = OrgDepartment(did, str(d.get("name") or did), parent)
                todo.append(did)
    people: dict[str, OrgPerson] = {}
    for did in list(depts):
        cursor = 0
        for _ in range(1000):
            data = await _json(
                await http.post(
                    f"{base}/topapi/v2/user/list",
                    params=q,
                    json={"dept_id": int(did), "cursor": cursor, "size": 100},
                ),
                "钉钉读人员",
            )
            if data.get("errcode", 0) != 0:
                raise _api_error("钉钉读人员", data)
            result = data.get("result") or {}
            for u in result.get("list") or []:
                uid = str(u.get("userid") or "")
                if not uid or uid in people:
                    continue
                people[uid] = OrgPerson(
                    id=uid,
                    name=str(u.get("name") or ""),
                    email=str(u.get("org_email") or u.get("email") or ""),
                    subjects=tuple(str(s) for s in (u.get("unionid"), uid) if s),
                    departments=tuple(str(x) for x in u.get("dept_id_list") or [did]),
                    active=bool(u.get("active", True)),
                    manager=str(u.get("manager_userid") or ""),
                )
            if not result.get("has_more"):
                break
            cursor = int(result.get("next_cursor") or 0)
    return Directory(list(depts.values()), list(people.values()))


async def read_feishu(http: httpx.AsyncClient, app_id: str, secret: str) -> Directory:
    base = "https://open.feishu.cn/open-apis"
    data = await _json(
        await http.post(
            f"{base}/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": secret},
        ),
        "飞书取令牌",
    )
    token = data.get("tenant_access_token") if isinstance(data, dict) else None
    if not token:
        raise _api_error("飞书取令牌", data)
    head = {"Authorization": f"Bearer {token}"}

    async def pages(path: str, params: dict[str, Any], where: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = ""
        for _ in range(2000):
            p = {**params, "page_size": 50, **({"page_token": page} if page else {})}
            data = await _json(await http.get(f"{base}{path}", params=p, headers=head), where)
            if data.get("code", 0) != 0:
                raise _api_error(where, data)
            body = data.get("data") or {}
            out += body.get("items") or []
            if not body.get("has_more"):
                break
            page = str(body.get("page_token") or "")
        return out

    kind = {"department_id_type": "open_department_id"}
    depts = [OrgDepartment("0", "全公司")]
    for d in await pages(
        "/contact/v3/departments/0/children", {**kind, "fetch_child": "true"}, "飞书读部门"
    ):
        did = str(d.get("open_department_id") or "")
        if did:
            depts.append(
                OrgDepartment(
                    did, str(d.get("name") or did), str(d.get("parent_department_id") or "0")
                )
            )
    people: dict[str, OrgPerson] = {}
    for dept in depts[:MAX_DEPARTMENTS]:
        for u in await pages(
            "/contact/v3/users/find_by_department",
            {**kind, "department_id": dept.id, "user_id_type": "open_id"},
            "飞书读人员",
        ):
            uid = str(u.get("open_id") or "")
            if not uid or uid in people:
                continue
            status = u.get("status") or {}
            people[uid] = OrgPerson(
                id=uid,
                name=str(u.get("name") or ""),
                email=str(u.get("enterprise_email") or u.get("email") or ""),
                subjects=tuple(str(s) for s in (u.get("union_id"), uid, u.get("user_id")) if s),
                departments=tuple(str(x) for x in u.get("department_ids") or [dept.id]),
                active=not (status.get("is_resigned") or status.get("is_frozen")),
                manager=str(u.get("leader_user_id") or ""),
            )
    return Directory(depts, list(people.values()))


async def read_wecom(http: httpx.AsyncClient, corp_id: str, secret: str) -> Directory:
    base = "https://qyapi.weixin.qq.com/cgi-bin"
    data = await _json(
        await http.get(f"{base}/gettoken", params={"corpid": corp_id, "corpsecret": secret}),
        "企业微信取令牌",
    )
    token = data.get("access_token") if isinstance(data, dict) else None
    if not token:
        raise _api_error("企业微信取令牌", data)
    data = await _json(
        await http.get(f"{base}/department/list", params={"access_token": token}),
        "企业微信读部门",
    )
    if data.get("errcode", 0) != 0:
        raise _api_error("企业微信读部门", data)
    depts = [
        OrgDepartment(str(d["id"]), str(d.get("name") or d["id"]), str(d.get("parentid") or ""))
        for d in data.get("department") or []
        if "id" in d
    ]
    root = min(
        (d for d in depts if not d.parent or d.parent == "0"),
        key=lambda d: int(d.id or 0),
        default=None,
    )
    data = await _json(
        await http.get(
            f"{base}/user/list",
            params={
                "access_token": token,
                "department_id": root.id if root else "1",
                "fetch_child": 1,
            },
        ),
        "企业微信读人员",
    )
    if data.get("errcode", 0) != 0:
        raise _api_error("企业微信读人员", data)
    people = [
        OrgPerson(
            id=str(u["userid"]),
            name=str(u.get("name") or ""),
            email=str(u.get("biz_mail") or u.get("email") or ""),
            subjects=(str(u["userid"]),),
            departments=tuple(str(x) for x in u.get("department") or []),
            # 1 active, 2 disabled, 4 not activated, 5 left
            active=int(u.get("status") or 1) in (1, 4),
            manager=str((u.get("direct_leader") or [""])[0] or ""),
        )
        for u in data.get("userlist") or []
        if u.get("userid")
    ]
    return Directory(depts, people)


def _dn_parts(dn: str) -> list[tuple[str, str]]:
    out = []
    for part in dn.split(","):
        k, _, v = part.strip().partition("=")
        if v:
            out.append((k.strip().lower(), v.strip()))
    return out


def read_ldap(server: Any, source: LdapSource) -> Directory:
    """Blocking: run in an executor. Uses the LDAP sign-in connection."""
    from ldap3 import SUBTREE

    from octop.infra.auth.ldap.client import LdapClient, LdapUnavailable
    from octop.infra.auth.ldap.config import config_from_row
    from octop.infra.auth.ldap.service import LdapAuthService

    services = server.services
    row = services.sso_repo.get_by_kind("ldap")
    config = config_from_row(row)
    if row is None or not config.is_configured():
        raise DirectoryError("还没有配置 LDAP 登录：先在“登录与安全”里填好目录服务器")
    service = LdapAuthService(services, server.user_manager)
    try:
        password = service._bind_password(row)
        client = LdapClient(config, password)
        conn = client._open_bound(config.bind_dn, password)
    except LdapUnavailable as exc:
        raise DirectoryError(f"连不上目录服务器：{exc}") from exc
    if conn is None:
        raise DirectoryError("目录服务器拒绝了服务账号")
    base = source.user_base_dn or config.user_base_dn
    attrs = [
        config.username_attribute,
        config.email_attribute,
        config.display_name_attribute,
        "userAccountControl",
    ]
    subject_attr = getattr(config, "subject_attribute", "") or ""
    if subject_attr:
        attrs.append(subject_attr)
    if source.department_attribute:
        attrs.append(source.department_attribute)
    try:
        entries = conn.extend.standard.paged_search(
            base,
            source.user_filter,
            SUBTREE,
            attributes=[a for a in attrs if a],
            paged_size=500,
            generator=True,
        )
        depts: dict[str, OrgDepartment] = {}
        people: list[OrgPerson] = []
        for e in entries:
            if e.get("type") != "searchResEntry" or len(people) >= MAX_PEOPLE:
                continue
            a = e.get("attributes") or {}

            def first(name: str, a: dict[str, Any] = a) -> str:
                v = a.get(name) if name else None
                if isinstance(v, list):
                    v = v[0] if v else ""
                return v.hex() if isinstance(v, bytes) else str(v or "")

            dn = str(e.get("dn") or "")
            if source.department_attribute:
                names = (
                    [first(source.department_attribute)]
                    if first(source.department_attribute)
                    else []
                )
                chain = list(names)
            else:
                chain = [v for k, v in reversed(_dn_parts(dn)) if k == "ou"]
            parent, dids = "", []
            for i in range(len(chain)):
                did = "ou:" + "/".join(chain[: i + 1]).lower()
                depts.setdefault(did, OrgDepartment(did, chain[i], parent))
                parent = did
            if parent:
                dids.append(parent)
            uac = first("userAccountControl")
            username = first(config.username_attribute)
            people.append(
                OrgPerson(
                    id=first(subject_attr) or dn,
                    name=first(config.display_name_attribute),
                    email=first(config.email_attribute),
                    username=username,
                    subjects=tuple(s for s in (first(subject_attr), dn) if s),
                    departments=tuple(dids),
                    active=not (uac.isdigit() and int(uac) & 2),
                )
            )
    finally:
        with contextlib.suppress(Exception):
            conn.unbind()
    return Directory(list(depts.values()), people)


# ── planning ────────────────────────────────────────────────────────────────


@dataclass
class LocalUser:
    id: int
    username: str
    email: str
    disabled: bool
    subjects: tuple[str, ...]


@dataclass
class Plan:
    create_groups: list[tuple[str, str]] = field(default_factory=list)  # (external id, name)
    rename_groups: list[tuple[str, str, str]] = field(default_factory=list)  # (group, old, new)
    members: dict[str, set[int]] = field(default_factory=dict)  # external dept id → user ids
    matched: dict[str, int] = field(default_factory=dict)  # person id → user id
    unmatched: list[OrgPerson] = field(default_factory=list)
    leavers: dict[int, str] = field(default_factory=dict)  # user id → reason
    managers: dict[int, int] = field(default_factory=dict)  # leaver → manager user id
    held: str = ""

    def summary(self, directory: Directory) -> dict[str, Any]:
        return {
            "departments": len(directory.departments),
            "people": len(directory.people),
            "matched": len(self.matched),
            "unmatched": len(self.unmatched),
            "unmatched_sample": [p.name or p.email or p.id for p in self.unmatched[:20]],
            "create_groups": [n for _, n in self.create_groups][:50],
            "create_count": len(self.create_groups),
            "rename_groups": [f"{o} → {n}" for _, o, n in self.rename_groups][:50],
            "leavers": len(self.leavers),
            "held": self.held,
        }


def match_people(
    directory: Directory, users: list[LocalUser]
) -> tuple[dict[str, int], list[OrgPerson]]:
    """Directory person → Octop account: sign-in identity, then email, then user name."""
    by_subject: dict[str, int] = {}
    by_email: dict[str, int] = {}
    by_name: dict[str, int] = {}
    for u in users:
        for s in u.subjects:
            by_subject.setdefault(s, u.id)
        if u.email:
            by_email.setdefault(u.email.strip().lower(), u.id)
        by_name.setdefault(u.username.strip().lower(), u.id)
    matched: dict[str, int] = {}
    unmatched: list[OrgPerson] = []
    taken: set[int] = set()
    for p in directory.people:
        uid = next((by_subject[s] for s in p.subjects if s in by_subject), None)
        if uid is None and p.email:
            uid = by_email.get(p.email.strip().lower())
        if uid is None and p.username:
            uid = by_name.get(p.username.strip().lower())
        if uid is None or uid in taken:
            unmatched.append(p)
            continue
        taken.add(uid)
        matched[p.id] = uid
    return matched, unmatched


def plan_sync(
    directory: Directory,
    users: list[LocalUser],
    links: dict[tuple[str, str], tuple[str, str]],
    group_names: dict[str, str],
    settings: OrgSyncSettings,
) -> Plan:
    """What a run would change. ``links``: (kind, external id) → (local id, name)."""
    plan = Plan()
    paths = directory.paths()
    taken_names = set(group_names.values())
    for d in directory.departments:
        name = (settings.group_prefix + paths[d.id])[:100]
        link = links.get(("dept", d.id))
        if link is None or link[0] not in group_names:
            if name in taken_names:
                name = f"{name}（同步）"[:100]
            plan.create_groups.append((d.id, name))
            taken_names.add(name)
        elif group_names[link[0]] != name and name not in taken_names:
            plan.rename_groups.append((link[0], group_names[link[0]], name))
            taken_names.add(name)
    plan.matched, plan.unmatched = match_people(directory, users)
    by_id = {u.id: u for u in users}
    active_ids = {p.id for p in directory.people if p.active}
    by_person = {p.id: p for p in directory.people}
    for p in directory.people:
        uid = plan.matched.get(p.id)
        if uid is None or not p.active:
            continue
        for did in p.departments:
            plan.members.setdefault(did, set()).add(uid)
    for d in directory.departments:
        plan.members.setdefault(d.id, set())
    # Leavers: matched now but inactive, or linked before and gone from the directory.
    for p in directory.people:
        uid = plan.matched.get(p.id)
        if uid is not None and not p.active and not by_id[uid].disabled:
            plan.leavers[uid] = "目录里标为离职或停用"
    for (kind, ext), (local, _) in links.items():
        if kind != "person" or ext in by_person or not local.isdigit():
            continue
        uid = int(local)
        u = by_id.get(uid)
        if u is not None and not u.disabled and uid not in plan.matched.values():
            plan.leavers[uid] = "已不在目录里"
    for p in directory.people:
        uid = plan.matched.get(p.id)
        if uid in plan.leavers and p.manager and p.manager in active_ids:
            mid = plan.matched.get(p.manager)
            if mid is not None:
                plan.managers[uid] = mid
    total = max(len(plan.matched), 1)
    if not directory.people:
        plan.held = "目录里一个人也没有，没有处理任何离职"
    elif len(plan.leavers) * 100 > settings.max_leaver_percent * total:
        plan.held = (
            f"离职的人数（{len(plan.leavers)}）超过了已对上的人的 {settings.max_leaver_percent}%，"
            "可能是目录读取不完整，没有处理任何离职"
        )
    return plan


# ── running ─────────────────────────────────────────────────────────────────


Reader = Callable[[Any, OrgSyncSettings], Awaitable[Directory]]


class OrgSync:
    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._db = rt.server.services.db
        self._task: asyncio.Task[None] | None = None
        self._running = asyncio.Lock()
        self.readers: dict[str, Reader] = {}

    def ensure_schema(self) -> None:
        with self._db.transaction() as conn:
            for stmt in SCHEMA:
                conn.execute(stmt)

    # settings
    def settings(self) -> OrgSyncSettings:
        body, _ = self.rt.store.get_policy(SETTINGS_NAME)
        return OrgSyncSettings.model_validate(body) if body else OrgSyncSettings()

    def public_settings(self) -> dict[str, Any]:
        s = self.settings().model_dump()
        s["app"] = {"app_id": s["app"]["app_id"], "has_secret": bool(s["app"]["app_secret"])}
        return s

    def save_settings(self, s: OrgSyncSettings, user_id: int) -> None:
        old = self.settings()
        if not s.app.app_secret and s.app.app_id == old.app.app_id:
            s.app.app_secret = old.app.app_secret
        if s.app.app_secret and s.app.app_secret != old.app.app_secret:
            s.app.app_secret = self._seal(s.app.app_secret)
        self.rt.store.put_policy(s.model_dump(), user_id, name=SETTINGS_NAME)

    def _seal(self, plain: str) -> str:
        from octop.infra.auth.sso.crypto import encrypt_secret

        sealed = encrypt_secret(self.rt.server.services.secret_repo, plain)
        return "enc:" + bytes(sealed).decode()

    def _unseal(self, stored: str) -> str:
        from octop.infra.auth.sso.crypto import decrypt_secret

        if not stored.startswith("enc:"):
            return stored
        return str(decrypt_secret(self.rt.server.services.secret_repo, stored[4:].encode()))

    def upload(self, body: FileDirectory, user_id: int) -> None:
        self.rt.store.put_policy(body.model_dump(), user_id, name=FILE_NAME)

    def uploaded(self) -> FileDirectory | None:
        body, _ = self.rt.store.get_policy(FILE_NAME)
        return FileDirectory.model_validate(body) if body else None

    def app_credentials(self, s: OrgSyncSettings) -> tuple[str, str]:
        """The app to read the directory with: its own, or the sign-in one."""
        if s.app.app_id and s.app.app_secret:
            return s.app.app_id, self._unseal(s.app.app_secret)
        from octop.infra.auth.sso.crypto import decrypt_secret

        row = self.rt.server.services.sso_repo.get_by_kind(SSO_KIND.get(s.source, ""))
        if row is None or not row.client_id or row.client_secret_enc is None:
            raise DirectoryError("没有填应用凭据，也没有找到同一平台的登录配置")
        app_id = s.app.app_id or row.client_id
        if s.source == "wecom":
            app_id = s.app.app_id or str((row.extra or {}).get("corp_id") or row.client_id)
        secret = decrypt_secret(self.rt.server.services.secret_repo, row.client_secret_enc)
        return app_id, str(secret)

    async def read(self, s: OrgSyncSettings) -> Directory:
        if s.source in self.readers:
            return await self.readers[s.source](self.rt, s)
        if s.source == "file":
            uploaded = self.uploaded()
            if uploaded is None:
                raise DirectoryError("还没有上传组织文件")
            return uploaded.directory()
        if s.source == "ldap":
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(None, read_ldap, self.rt.server, s.ldap)
        app_id, secret = self.app_credentials(s)
        http = self.rt.http()
        try:
            if s.source == "dingtalk":
                return await read_dingtalk(http, app_id, secret)
            if s.source == "feishu":
                return await read_feishu(http, app_id, secret)
            return await read_wecom(http, app_id, secret)
        except httpx.HTTPError as exc:
            raise DirectoryError(f"连不上{s.source}：{exc}") from exc

    # local state
    def local_users(self) -> list[LocalUser]:
        repo = self.rt.server.services.user_repo
        out = []
        for u in repo.list(include_disabled=True):
            subjects = tuple(str(i.subject) for i in repo.list_sso_identities(u.id))
            if getattr(u, "sso_subject", None):
                subjects += (str(u.sso_subject),)
            out.append(
                LocalUser(
                    id=int(u.id),
                    username=str(u.username),
                    email=str(getattr(u, "email", "") or ""),
                    disabled=bool(int(getattr(u, "disabled", 0) or 0)),
                    subjects=subjects,
                )
            )
        return out

    def links(self, source: str) -> dict[tuple[str, str], tuple[str, str]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT kind, external_id, local_id, name FROM mindpool_org_links WHERE source = ?",
                (source,),
            ).fetchall()
        return {(r["kind"], r["external_id"]): (r["local_id"], r["name"]) for r in map(dict, rows)}

    def _link(self, conn: Any, source: str, kind: str, ext: str, local: str, name: str) -> None:
        conn.execute(
            "INSERT INTO mindpool_org_links(source, kind, external_id, local_id, name, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (source, kind, external_id) "
            "DO UPDATE SET local_id = excluded.local_id, name = excluded.name, "
            "updated_at = excluded.updated_at",
            (source, kind, ext, local, name[:200], now()),
        )

    def synced_groups(self) -> set[str]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT local_id FROM mindpool_org_links WHERE kind = 'dept'"
            ).fetchall()
        return {str(dict(r)["local_id"]) for r in rows}

    # one run
    async def run(self, *, dry_run: bool, user_id: int = 0) -> dict[str, Any]:
        if self._running.locked():
            raise DirectoryError("上一次同步还没结束")
        async with self._running:
            s = self.settings()
            rid = str(new_ulid())
            with self._db.transaction() as conn:
                conn.execute(
                    "INSERT INTO mindpool_org_runs(id, started_at, source, dry_run, started_by) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (rid, now(), s.source, int(dry_run), user_id),
                )
            try:
                directory = await self.read(s)
                summary = await self._apply(directory, s, dry_run=dry_run, by=user_id)
            except Exception as exc:
                logger.warning("mindpool org sync failed: %s", exc)
                error = str(exc) if isinstance(exc, DirectoryError) else f"同步出错：{exc}"
                self._finish(rid, "failed", {}, error)
                if not dry_run:
                    self.rt.alerts.notify(
                        f"orgsync:{rid}", f"【Mindpool】组织同步失败：{error[:200]}"
                    )
                return self.get_run(rid)
            status = "held" if summary.get("held") else "ok"
            self._finish(rid, status, summary, "")
            if status == "held" and not dry_run:
                self.rt.alerts.notify(f"orgsync:{rid}", f"【Mindpool】组织同步：{summary['held']}")
            return self.get_run(rid)

    def _finish(self, rid: str, status: str, summary: dict[str, Any], error: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE mindpool_org_runs SET finished_at = ?, status = ?, summary = ?, error = ? "
                "WHERE id = ?",
                (now(), status, json.dumps(summary, ensure_ascii=False), error[:1000], rid),
            )

    async def _apply(
        self, directory: Directory, s: OrgSyncSettings, *, dry_run: bool, by: int
    ) -> dict[str, Any]:
        repos = self.rt.server.services.repos
        groups = {g.user_group_id: g.name for g in repos.user_group_repo.list_all()}
        users = self.local_users()
        links = self.links(s.source)
        plan = plan_sync(directory, users, links, groups, s)
        summary = plan.summary(directory)
        if dry_run:
            summary["leaver_names"] = [self.rt.user_label(u) for u in list(plan.leavers)[:50]]
            return summary
        dept_group: dict[str, str] = {
            ext: local
            for (kind, ext), (local, _) in links.items()
            if kind == "dept" and local in groups
        }
        names = dict(plan.create_groups)
        for ext, name in plan.create_groups:
            row = repos.user_group_repo.create(name=name, description="由组织同步创建")
            dept_group[ext] = row.user_group_id
        for gid, _, name in plan.rename_groups:
            repos.user_group_repo.update(gid, name=name)
        changed = 0
        for ext, gid in dept_group.items():
            want = plan.members.get(ext)
            if want is None:
                continue
            have = set(map(int, repos.user_group_member_repo.user_ids_for_group(gid)))
            if have != want:
                repos.user_group_member_repo.replace(gid, sorted(want))
                changed += len(have ^ want)
        paths = directory.paths()
        with self._db.transaction() as conn:
            for ext, gid in dept_group.items():
                self._link(conn, s.source, "dept", ext, gid, names.get(ext) or paths.get(ext, ""))
            for pid, uid in plan.matched.items():
                self._link(conn, s.source, "person", pid, str(uid), "")
        summary["membership_changes"] = changed
        found = self.note_leavers(plan.leavers)
        summary["new_leavers"] = found
        handled = 0
        if s.leavers == "handle" and not plan.held:
            for uid in plan.leavers:
                try:
                    await self.offboard(uid, plan.managers.get(uid, 0), by=by)
                    handled += 1
                except Exception:
                    logger.exception("mindpool: offboarding %s failed", uid)
        summary["handled"] = handled
        return summary

    # leavers
    def note_leavers(self, leavers: dict[int, str]) -> int:
        new = 0
        with self._db.transaction() as conn:
            for uid, reason in leavers.items():
                cur = conn.execute(
                    "INSERT INTO mindpool_leavers(user_id, reason, found_at) VALUES (?, ?, ?) "
                    "ON CONFLICT (user_id) DO NOTHING",
                    (uid, reason, now()),
                )
                new += int(getattr(cur, "rowcount", 0) or 0)
        return new

    def leavers(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mindpool_leavers ORDER BY status = 'pending' DESC, found_at DESC "
                "LIMIT 500"
            ).fetchall()
        out = []
        for r in map(dict, rows):
            r["summary"] = json.loads(r["summary"] or "{}")
            r["user_label"] = self.rt.user_label(int(r["user_id"]))
            r["successor_label"] = (
                self.rt.user_label(int(r["successor_id"])) if r["successor_id"] else ""
            )
            out.append(r)
        return out

    def keep(self, user_id: int, by: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE mindpool_leavers SET status = 'kept', handled_at = ?, handled_by = ? "
                "WHERE user_id = ? AND status = 'pending'",
                (now(), by, user_id),
            )

    async def offboard(
        self, user_id: int, successor_id: int, *, by: int, reason: str = ""
    ) -> dict[str, Any]:
        """Close everything a leaver had: account, computers, digital twin."""
        rt = self.rt
        repo = rt.server.services.user_repo
        row = repo.get(user_id)
        if row is None:
            raise DirectoryError("找不到这个账号")
        if successor_id and (successor_id == user_id or not rt.user_active(successor_id)):
            raise DirectoryError("继任者要是另一位在职员工")
        summary: dict[str, Any] = {}
        if not int(getattr(row, "disabled", 0) or 0):
            manager = getattr(rt.server, "user_manager", None)
            if manager is not None:
                await manager.disable(str(row.username))
            else:
                repo.set_disabled(user_id, True)
            summary["account"] = "disabled"
        else:
            summary["account"] = "already"
        revoked = 0
        for d in rt.store.list_devices(user_id):
            if d.status == "active" and rt.store.revoke_device(d.device_id):
                revoked += 1
        summary["devices"] = revoked
        twin = rt.twins.get(user_id)
        if twin is None:
            summary["twin"] = "none"
        elif twin.get("status") == "frozen":
            summary["twin"] = "already"
        else:
            try:
                rt.twins.hand_over(user_id, successor_id)
                summary["twin"] = "handed" if successor_id else "frozen"
            except Exception as exc:
                summary["twin"] = f"failed: {exc}"
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mindpool_leavers(user_id, reason, found_at) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id) DO NOTHING",
                (user_id, reason or "管理员办理", now()),
            )
            conn.execute(
                "UPDATE mindpool_leavers SET status = 'done', handled_at = ?, handled_by = ?, "
                "successor_id = ?, summary = ? WHERE user_id = ?",
                (now(), by, successor_id, json.dumps(summary), user_id),
            )
        return summary

    # runs
    def get_run(self, rid: str) -> dict[str, Any]:
        with self._db.connect() as conn:
            r = conn.execute("SELECT * FROM mindpool_org_runs WHERE id = ?", (rid,)).fetchone()
        d = dict(r)
        d["summary"] = json.loads(d["summary"] or "{}")
        return d

    def runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mindpool_org_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for r in map(dict, rows):
            r["summary"] = json.loads(r["summary"] or "{}")
            out.append(r)
        return out

    def last_real_run(self) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM mindpool_org_runs WHERE dry_run = 0 ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        return dict(r) if r else None

    # schedule
    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def due(self) -> bool:
        s = self.settings()
        if not s.enabled or (s.source == "file" and self.uploaded() is None):
            return False
        last = self.last_real_run()
        return last is None or now() - int(last["started_at"]) >= s.interval_hours * 3600

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(CHECK_EVERY)
            try:
                if self.due() and self.rt.cluster.lead("orgsync", 3600):
                    await self.run(dry_run=False)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("mindpool org sync loop failed")
