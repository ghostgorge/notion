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

from .. import audit, sso
from ..config import get_settings
from ..db import get_session
from ..models import User
from ..schemas import LoginIn, LoginOut, MeUpdate, UserOut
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


@router.post("/login", response_model=LoginOut)
async def login(body: LoginIn, request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    login_name = body.email.strip()
    email = login_name.lower()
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

    if not ok or user is None:
        audit.record(session, "login.failed", request=request, email=email[:255],
                     detail={"method": "ldap" if settings.ldap_enabled else "password"})
        await session.commit()
        raise HTTPException(400, "账号或密码错误")
    if not user.is_active:
        raise HTTPException(403, "账号已停用，请联系管理员")
    user.last_login_at = datetime.now(UTC)
    audit.record(session, "login", user=user, request=request, detail={"method": user.auth_source})
    await session.commit()
    await session.refresh(user)

    token = create_token(user.id)
    _set_session_cookie(response, token)
    return LoginOut(token=token, user=UserOut.model_validate(user))


@router.post("/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(current_user)):
    return user


@router.patch("/me", response_model=UserOut)
async def update_me(
    body: MeUpdate, request: Request, user: User = Depends(session_user), session: AsyncSession = Depends(get_session)
):
    user = await session.merge(user)
    if body.name is not None:
        user.name = body.name.strip()
    if body.new_password is not None:
        if user.auth_source != "local":
            raise HTTPException(400, "企业账号的密码请在统一身份系统中修改")
        if not body.old_password or not verify_password(body.old_password, user.password_hash):
            raise HTTPException(400, "原密码错误")
        user.password_hash = hash_password(body.new_password)
        audit.record(session, "password.change", user=user, request=request)
    await session.commit()
    return user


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
    token = create_token(user.id)
    # 令牌放在 # 之后，不会出现在服务器日志和 Referer 中
    resp = RedirectResponse(f"/sso#token={token}&next={quote(flow.get('next') or '/')}", status_code=302)
    _set_session_cookie(resp, token)
    resp.delete_cookie(OIDC_COOKIE, path="/api/auth/oidc")
    return resp
