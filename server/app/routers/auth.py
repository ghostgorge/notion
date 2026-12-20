import asyncio
import secrets
import time
from datetime import UTC, datetime
from urllib.parse import quote, urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pydantic import BaseModel, Field

from .. import audit, orgsettings, passwords, sso, throttle, totp
from ..config import get_settings
from ..db import get_session
from ..models import User
from ..schemas import LoginIn, LoginOut, MeOut, MeUpdate, UserOut
from ..security import COOKIE_NAME, create_token, current_user, hash_password, session_user, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

OIDC_COOKIE = "weimian_oidc"


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.token_expire_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def mfa_policy_applies(user: User, policy: str) -> bool:
    """组织是否要求该账号启用双因素认证。企业账号（LDAP / OIDC）由统一身份系统负责。"""
    if user.auth_source != "local":
        return False
    return policy == "all" or (policy == "admins" and user.role == "admin")


def password_expired(user: User) -> bool:
    days = get_settings().password_max_age_days
    if days <= 0 or user.auth_source != "local":
        return False
    changed = user.password_changed_at or user.created_at
    return changed is not None and (datetime.now(UTC) - changed).days >= days


def _check_otp(user: User, code: str) -> str | None:
    """校验动态验证码或恢复码；返回使用的方式，失败返回 None。恢复码一次性。"""
    code = code.strip().replace(" ", "")
    if user.totp_secret and totp.verify(user.totp_secret, code):
        return "totp"
    hashed = totp.hash_code(code)
    remaining = list(user.totp_recovery or [])
    if hashed in remaining:
        remaining.remove(hashed)
        user.totp_recovery = remaining
        return "recovery"
    return None


@router.post("/login", response_model=LoginOut)
async def login(body: LoginIn, request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    login_name = body.email.strip()
    email = login_name.lower()
    ip = audit.client_ip(request) or ""
    wait = await throttle.locked_minutes(session, email, ip)
    if wait:
        raise HTTPException(429, f"尝试次数过多，请 {wait} 分钟后再试")
    user = (await session.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()

    if user is not None and user.auth_source == "local":
        ok = verify_password(body.password, user.password_hash)
    elif settings.ldap_enabled and (user is None or user.auth_source == "ldap"):
        # LDAP / AD：既可以输入邮箱，也可以输入域账号
        try:
            ident = await asyncio.to_thread(sso.ldap_authenticate, login_name, body.password)
        except Exception as exc:  # noqa: BLE001  目录服务不可用时给出明确提示
            sso.log.warning("LDAP 登录失败：%s", exc)
            raise HTTPException(503, "目录服务暂时不可用，请稍后再试") from exc
        ok = ident is not None
        if ok:
            try:
                user = await sso.provision(session, ident)
            except sso.SSOError as exc:
                raise HTTPException(403, str(exc)) from exc
    else:
        ok = False

    async def fail(reason: str, message: str = "账号或密码错误", code: int = 400):
        locked = await throttle.record_failure(session, email, ip)
        audit.record(session, "login.failed", user=user if reason == "otp" else None, request=request,
                     email=email[:255], detail={"method": "ldap" if settings.ldap_enabled else "password", "reason": reason})
        if locked:
            audit.record(session, "login.locked", request=request, email=email[:255],
                         detail={"minutes": settings.login_lock_minutes})
        await session.commit()
        raise HTTPException(code, message)

    if not ok or user is None:
        await fail("password")
    if not user.is_active:
        raise HTTPException(403, "账号已停用，请联系管理员")
    method = user.auth_source
    if user.totp_enabled and user.auth_source == "local":
        if not body.otp:
            # 密码正确，但还需要动态验证码：不发令牌，前端显示验证码输入框
            await session.commit()
            return LoginOut(mfa_required=True)
        used = _check_otp(user, body.otp)
        if used is None:
            await fail("otp", "验证码错误或已过期")
        method += "+" + used
    await throttle.clear(session, email)
    user.last_login_at = datetime.now(UTC)
    audit.record(session, "login", user=user, request=request, detail={"method": method})
    await session.commit()
    await session.refresh(user)

    token = create_token(user.id, user.token_version)
    _set_session_cookie(response, token)
    return LoginOut(token=token, user=UserOut.model_validate(user))


@router.post("/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)


@router.post("/logout-all", status_code=204)
async def logout_all(
    request: Request, response: Response, user: User = Depends(session_user), session: AsyncSession = Depends(get_session)
):
    """退出所有设备：令牌版本加一，已签发的登录令牌全部失效（含本设备）。"""
    user = await session.merge(user)
    user.token_version = (user.token_version or 0) + 1
    audit.record(session, "session.revoke_all", user=user, request=request)
    await session.commit()
    response.delete_cookie(COOKIE_NAME)


async def _me_out(session: AsyncSession, user: User, token: str | None = None) -> MeOut:
    policy = await orgsettings.get(session, "mfa_required")
    out = MeOut.model_validate(user)
    out.mfa_setup_required = mfa_policy_applies(user, policy) and not user.totp_enabled
    out.password_expired = password_expired(user)
    out.token = token
    return out


@router.get("/me", response_model=MeOut)
async def me(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return await _me_out(session, user)


@router.patch("/me", response_model=MeOut)
async def update_me(
    body: MeUpdate, request: Request, response: Response,
    user: User = Depends(session_user), session: AsyncSession = Depends(get_session),
):
    user = await session.merge(user)
    token = None
    if body.name is not None:
        user.name = body.name.strip()
    if body.new_password is not None:
        if user.auth_source != "local":
            raise HTTPException(400, "企业账号的密码请在统一身份系统中修改")
        if not body.old_password or not verify_password(body.old_password, user.password_hash):
            raise HTTPException(400, "原密码错误")
        if body.new_password == body.old_password:
            raise HTTPException(400, "新密码不能与原密码相同")
        passwords.check(body.new_password, user.email)
        user.password_hash = hash_password(body.new_password)
        user.password_changed_at = datetime.now(UTC)
        # 其他设备上的登录随之失效；本设备换发新令牌
        user.token_version = (user.token_version or 0) + 1
        token = create_token(user.id, user.token_version)
        _set_session_cookie(response, token)
        audit.record(session, "password.change", user=user, request=request)
    await session.commit()
    await session.refresh(user)
    return await _me_out(session, user, token)


# ------------------------------------------------------------------ 双因素认证（TOTP）


class OtpIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class PasswordConfirm(BaseModel):
    password: str = Field(default="", max_length=128)
    code: str = Field(default="", max_length=32)


@router.post("/2fa/setup")
async def mfa_setup(user: User = Depends(session_user), session: AsyncSession = Depends(get_session)):
    """生成新的密钥（尚未启用），返回二维码，用户用验证器 App 扫码后再调用 enable。"""
    if user.auth_source != "local":
        raise HTTPException(400, "企业账号的双因素认证由统一身份系统负责")
    user = await session.merge(user)
    if user.totp_enabled:
        raise HTTPException(400, "双因素认证已启用，如需更换请先关闭")
    secret = totp.new_secret()
    user.totp_secret = secret
    await session.commit()
    uri = totp.otpauth_uri(secret, user.email, "位面")
    return {"secret": secret, "otpauth_uri": uri, "qr": totp.qr_svg_data_uri(uri)}


@router.post("/2fa/enable")
async def mfa_enable(
    body: OtpIn, request: Request, user: User = Depends(session_user), session: AsyncSession = Depends(get_session)
):
    user = await session.merge(user)
    if user.totp_enabled:
        raise HTTPException(400, "双因素认证已启用")
    if not user.totp_secret or not totp.verify(user.totp_secret, body.code.strip()):
        raise HTTPException(400, "验证码不正确，请确认手机时间准确后重试")
    codes = totp.new_recovery_codes()
    user.totp_enabled = True
    user.totp_recovery = [totp.hash_code(c) for c in codes]
    audit.record(session, "mfa.enable", user=user, request=request)
    await session.commit()
    # 恢复码只在此时展示一次
    return {"recovery_codes": codes}


@router.post("/2fa/disable", status_code=204)
async def mfa_disable(
    body: PasswordConfirm, request: Request, user: User = Depends(session_user), session: AsyncSession = Depends(get_session)
):
    user = await session.merge(user)
    if not user.totp_enabled:
        return
    if mfa_policy_applies(user, await orgsettings.get(session, "mfa_required")):
        raise HTTPException(400, "组织要求启用双因素认证，不能关闭")
    if not verify_password(body.password, user.password_hash) or _check_otp(user, body.code) is None:
        raise HTTPException(400, "密码或验证码错误")
    user.totp_enabled, user.totp_secret, user.totp_recovery = False, None, None
    audit.record(session, "mfa.disable", user=user, request=request)
    await session.commit()


# ------------------------------------------------------------------ OIDC 单点登录


def _redirect_uri(request: Request) -> str:
    base = get_settings().public_url.rstrip("/") or str(request.base_url).rstrip("/")
    return f"{base}/api/auth/oidc/callback"


def _fail(message: str) -> RedirectResponse:
    return RedirectResponse(f"/login?sso_error={quote(message)}", status_code=302)


@router.get("/oidc/login")
async def oidc_login(request: Request, next: str = "/"):
    s = get_settings()
    if not s.oidc_enabled:
        raise HTTPException(404, "未启用单点登录")
    try:
        meta = await sso.oidc_discovery()
    except Exception as exc:  # noqa: BLE001
        sso.log.warning("OIDC discovery failed: %s", exc)
        return _fail("统一身份服务暂时不可用")
    verifier, challenge = sso.pkce_pair()
    state = secrets.token_urlsafe(24)
    safe_next = next if next.startswith("/") and not next.startswith("//") else "/"
    params = {
        "response_type": "code",
        "client_id": s.oidc_client_id,
        "redirect_uri": _redirect_uri(request),
        "scope": s.oidc_scopes,
        "state": state,
        "nonce": secrets.token_urlsafe(16),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    sep = "&" if "?" in meta["authorization_endpoint"] else "?"
    resp = RedirectResponse(meta["authorization_endpoint"] + sep + urlencode(params), status_code=302)
    flow = jwt.encode({"state": state, "verifier": verifier, "next": safe_next, "exp": int(time.time()) + 600},
                      s.secret_key, algorithm="HS256")
    resp.set_cookie(OIDC_COOKIE, flow, max_age=600, httponly=True, samesite="lax", secure=s.cookie_secure, path="/api/auth/oidc")
    return resp


@router.get("/oidc/callback")
async def oidc_callback(
    request: Request, code: str = "", state: str = "", error: str = "", session: AsyncSession = Depends(get_session)
):
    s = get_settings()
    if not s.oidc_enabled:
        raise HTTPException(404, "未启用单点登录")
    if error:
        return _fail(f"身份服务拒绝了登录：{error[:100]}")
    try:
        flow = jwt.decode(request.cookies.get(OIDC_COOKIE, ""), s.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return _fail("登录请求已过期，请重新登录")
    if not code or not secrets.compare_digest(str(flow.get("state", "")), state):
        return _fail("登录请求校验失败，请重新登录")
    try:
        ident = await sso.oidc_exchange(code, flow["verifier"], _redirect_uri(request))
        user = await sso.provision(session, ident)
    except sso.SSOError as exc:
        await session.rollback()
        audit.record(session, "login.failed", request=request, detail={"method": "oidc", "reason": str(exc)})
        await session.commit()
        return _fail(str(exc))
    except Exception as exc:  # noqa: BLE001
        sso.log.warning("OIDC callback failed: %s", exc)
        return _fail("统一身份服务暂时不可用")
    audit.record(session, "login", user=user, request=request, detail={"method": "oidc"})
    await session.commit()
    token = create_token(user.id, user.token_version or 0)
    # 令牌放在 # 之后，不会出现在服务器日志和 Referer 中
    resp = RedirectResponse(f"/sso#token={token}&next={quote(flow.get('next') or '/')}", status_code=302)
    _set_session_cookie(resp, token)
    resp.delete_cookie(OIDC_COOKIE, path="/api/auth/oidc")
    return resp
