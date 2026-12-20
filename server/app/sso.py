"""企业身份接入：LDAP / Active Directory 账号密码登录，以及 OIDC 单点登录。

两种方式登录的用户都会在位面中自动建档（auth_source = ldap / oidc），
之后的页面权限、团队等与本地账号完全一致。
"""

import base64
import hashlib
import logging
import secrets
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import Group, GroupMember, User
from .security import hash_password

log = logging.getLogger("weimian.sso")
LDAP_GROUP_NOTE = "由 LDAP 同步"
DEFAULT_LDAP_FILTER = "(|(mail={login})(uid={login})(sAMAccountName={login}))"


@dataclass
class ExternalIdentity:
    source: str  # ldap | oidc
    external_id: str
    email: str
    name: str
    groups: list[str] = field(default_factory=list)


class SSOError(Exception):
    pass


# ------------------------------------------------------------------ LDAP

# 测试时替换为返回 MOCK_SYNC 连接的函数：factory(user_dn | None, password | None) -> ldap3.Connection
ldap_connection_factory = None


def _ldap_connection(user: str | None, password: str | None):
    import ldap3

    if ldap_connection_factory is not None:
        return ldap_connection_factory(user, password)
    s = get_settings()
    server = ldap3.Server(s.ldap_url, get_info=ldap3.NONE, connect_timeout=5)
    conn = ldap3.Connection(server, user=user, password=password, receive_timeout=10, raise_exceptions=False)
    if s.ldap_start_tls:
        conn.open()
        conn.start_tls()
    return conn


def _first(entry: dict, attr: str) -> str:
    value = entry.get(attr)
    if isinstance(value, list):
        value = value[0] if value else ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return str(value or "").strip()


def _cn(dn: str) -> str:
    first = dn.split(",", 1)[0]
    return first.split("=", 1)[1].strip() if "=" in first else dn.strip()


def ldap_authenticate(login: str, password: str) -> ExternalIdentity | None:
    """同步函数（在线程中调用）：先用服务账号查找用户 DN，再用用户密码绑定验证。"""
    from ldap3.utils.conv import escape_filter_chars

    s = get_settings()
    if not login or not password:
        return None  # 空密码会变成匿名绑定，必须拒绝
    svc = _ldap_connection(s.ldap_bind_dn or None, s.ldap_bind_password or None)
    try:
        if not svc.bind():
            raise SSOError(f"LDAP 服务账号绑定失败：{svc.result.get('description')}")
        query = (s.ldap_user_filter or DEFAULT_LDAP_FILTER).replace("{login}", escape_filter_chars(login))
        attrs = [s.ldap_email_attr, s.ldap_name_attr, "cn", "uid", "sAMAccountName"]
        if s.ldap_sync_groups:
            attrs.append(s.ldap_group_attr)
        svc.search(s.ldap_base_dn, query, attributes=attrs, size_limit=2)
        entries = [e for e in svc.response or [] if e.get("type") == "searchResEntry"]
        if len(entries) != 1:
            return None
        dn = entries[0]["dn"]
        found = dict(entries[0].get("attributes") or {})
    finally:
        svc.unbind()

    conn = _ldap_connection(dn, password)
    try:
        if not conn.bind():
            return None
    finally:
        conn.unbind()

    email = _first(found, s.ldap_email_attr).lower()
    if not email:
        uid = _first(found, "uid") or _first(found, "sAMAccountName") or login
        email = uid if "@" in uid else f"{uid}@ldap.local"
    name = _first(found, s.ldap_name_attr) or _first(found, "cn") or email.split("@")[0]
    groups = []
    if s.ldap_sync_groups:
        raw = found.get(s.ldap_group_attr) or []
        groups = [_cn(g.decode() if isinstance(g, bytes) else str(g)) for g in (raw if isinstance(raw, list) else [raw])]
    return ExternalIdentity("ldap", dn, email, name[:100], [g for g in groups if g])


# ------------------------------------------------------------------ OIDC

# 测试时替换为 httpx.MockTransport
oidc_transport: httpx.AsyncBaseTransport | None = None
_discovery: dict = {"at": 0.0, "data": None}


async def oidc_discovery() -> dict:
    s = get_settings()
    if _discovery["data"] and time.time() - _discovery["at"] < 3600:
        return _discovery["data"]
    url = s.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
    async with httpx.AsyncClient(timeout=10, transport=oidc_transport) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    for key in ("authorization_endpoint", "token_endpoint"):
        if key not in data:
            raise SSOError(f"OIDC 配置缺少 {key}")
    _discovery.update(at=time.time(), data=data)
    return data


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


async def oidc_exchange(code: str, verifier: str, redirect_uri: str) -> ExternalIdentity:
    s = get_settings()
    meta = await oidc_discovery()
    async with httpx.AsyncClient(timeout=15, transport=oidc_transport) as client:
        resp = await client.post(meta["token_endpoint"], data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": s.oidc_client_id,
            "client_secret": s.oidc_client_secret,
            "code_verifier": verifier,
        }, headers={"Accept": "application/json"})
        if resp.status_code != 200:
            raise SSOError(f"换取令牌失败（{resp.status_code}）")
        access_token = resp.json().get("access_token")
        if not access_token or not meta.get("userinfo_endpoint"):
            raise SSOError("身份服务没有返回用户信息")
        info_resp = await client.get(meta["userinfo_endpoint"], headers={"Authorization": f"Bearer {access_token}"})
        if info_resp.status_code != 200:
            raise SSOError(f"读取用户信息失败（{info_resp.status_code}）")
        info = info_resp.json()
    sub = str(info.get("sub") or "")
    email = str(info.get("email") or "").strip().lower()
    if not sub or not email:
        raise SSOError("身份服务没有返回邮箱，请在客户端配置中开放 email 范围")
    if info.get("email_verified") is False:
        raise SSOError("该邮箱尚未在身份服务中验证")
    domains = [d.strip().lower().lstrip("@") for d in s.oidc_allowed_domains.split(",") if d.strip()]
    if domains and email.rsplit("@", 1)[-1] not in domains:
        raise SSOError("该邮箱域名不允许登录")
    name = str(info.get("name") or info.get("preferred_username") or email.split("@")[0])
    return ExternalIdentity("oidc", sub, email, name[:100])


# ------------------------------------------------------------------ 建档


async def provision(session: AsyncSession, ident: ExternalIdentity) -> User:
    """找到（或创建）外部身份对应的位面账号。"""
    s = get_settings()
    user = (await session.execute(
        select(User).where(User.auth_source == ident.source, User.external_id == ident.external_id)
    )).scalar_one_or_none()
    if user is None:
        user = (await session.execute(select(User).where(func.lower(User.email) == ident.email))).scalar_one_or_none()
        if user is not None:
            if user.auth_source == "local" and user.role == "admin" and ident.source == "ldap":
                # 本地管理员不允许被同名 LDAP 账号接管
                raise SSOError("该邮箱属于本地管理员账号，请使用本地密码登录")
            user.auth_source = ident.source
            user.external_id = ident.external_id
    if user is None:
        if not s.sso_auto_create:
            raise SSOError("账号尚未开通，请联系管理员")
        from . import seats
        try:
            await seats.ensure_seat(session)
        except Exception as exc:  # noqa: BLE001  座席已满
            raise SSOError("授权座席已满，请联系管理员") from exc
        user = User(
            id=uuid.uuid4(), email=ident.email, name=ident.name, role="member",
            # 外部账号不能使用本地密码登录：写入一个随机密码的哈希
            password_hash=hash_password(secrets.token_urlsafe(24)),
            auth_source=ident.source, external_id=ident.external_id,
        )
        session.add(user)
        await session.flush()
    elif ident.name and user.name != ident.name:
        user.name = ident.name
    if not user.is_active:
        raise SSOError("账号已停用，请联系管理员")
    if ident.source == "ldap" and s.ldap_sync_groups:
        await _sync_groups(session, user, ident.groups)
    user.last_login_at = datetime.now(UTC)
    return user


async def _sync_groups(session: AsyncSession, user: User, names: list[str]) -> None:
    wanted = {n[:100] for n in names}
    existing = {g.name: g for g in (await session.execute(select(Group).where(Group.name.in_(wanted)))).scalars()} if wanted else {}
    for name in wanted - set(existing):
        g = Group(id=uuid.uuid4(), name=name, description=LDAP_GROUP_NOTE)
        session.add(g)
        existing[name] = g
    await session.flush()
    current = set((await session.execute(select(GroupMember.group_id).where(GroupMember.user_id == user.id))).scalars())
    for g in existing.values():
        if g.id not in current:
            session.add(GroupMember(group_id=g.id, user_id=user.id))
    # 只移除由 LDAP 同步创建的团队中已不再属于的成员关系，手工维护的团队不受影响
    synced = set((await session.execute(select(Group.id).where(Group.description == LDAP_GROUP_NOTE))).scalars())
    stale = (current & synced) - {g.id for g in existing.values()}
    if stale:
        await session.execute(delete(GroupMember).where(GroupMember.user_id == user.id, GroupMember.group_id.in_(stale)))
