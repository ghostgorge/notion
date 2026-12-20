import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .db import get_session
from .models import ApiToken, User

COOKIE_NAME = "weimian_token"
_ALGO = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def create_token(user_id: uuid.UUID, version: int = 0) -> str:
    """登录令牌。ver 为账号的令牌版本：修改密码、强制下线后版本加一，旧令牌随即失效。"""
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "ver": version, "iat": now, "exp": now + timedelta(hours=settings.token_expire_hours)}
    return jwt.encode(payload, settings.secret_key, algorithm=_ALGO)


def decode_claims(token: str) -> tuple[uuid.UUID, int] | None:
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=[_ALGO])
        return uuid.UUID(payload["sub"]), int(payload.get("ver", 0))
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        return None


def decode_token(token: str) -> uuid.UUID | None:
    claims = decode_claims(token)
    return claims[0] if claims else None


def token_valid_for(user: User | None, version: int) -> bool:
    return user is not None and user.is_active and (user.token_version or 0) == version


def token_from_request(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(COOKIE_NAME)


API_TOKEN_PREFIX = "wm_"
_READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def new_api_token() -> tuple[str, str, str]:
    """生成 API 令牌，返回 (明文, 展示用前缀, sha256 摘要)。数据库只保存摘要。"""
    raw = API_TOKEN_PREFIX + secrets.token_urlsafe(32)
    return raw, raw[:10], hash_api_token(raw)


def hash_api_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


async def _api_token_user(request: Request, session: AsyncSession, raw: str) -> uuid.UUID | None:
    token = (
        await session.execute(select(ApiToken).where(ApiToken.token_hash == hash_api_token(raw)))
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if token is None or token.revoked_at is not None or (token.expires_at and token.expires_at <= now):
        return None
    if token.scope == "read" and request.method not in _READ_METHODS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "该 API 令牌只有只读权限")
    request.state.api_token = token
    # 最近使用时间精确到分钟即可，避免每个请求都写库
    if token.last_used_at is None or now - token.last_used_at > timedelta(minutes=1):
        await session.execute(update(ApiToken).where(ApiToken.id == token.id).values(last_used_at=now))
        await session.commit()
    return token.user_id


async def current_user(request: Request, session: AsyncSession = Depends(get_session)) -> User:
    token = token_from_request(request)
    version: int | None = None
    if token and token.startswith(API_TOKEN_PREFIX):
        user_id = await _api_token_user(request, session, token)
    else:
        claims = decode_claims(token) if token else None
        user_id, version = claims if claims else (None, None)
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登录或登录已过期")
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "账号不存在或已停用")
    if version is not None and (user.token_version or 0) != version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "登录已失效（密码已修改或已被强制下线），请重新登录")
    return user


async def session_user(request: Request, user: User = Depends(current_user)) -> User:
    """只允许登录会话（不允许 API 令牌）调用的接口，例如创建新的令牌。"""
    if getattr(request.state, "api_token", None) is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "该操作不能使用 API 令牌")
    return user


async def admin_user(user: User = Depends(session_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "需要管理员权限")
    return user


class SecurityHeadersMiddleware:
    """API 响应的基础安全头（Nginx 也会添加，这里保证直连 API 时同样生效）。"""

    HEADERS = [
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"x-frame-options", b"SAMEORIGIN"),
    ]

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        no_store = scope.get("path", "").startswith(("/api/auth", "/api/admin"))

        async def _send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                headers += [(k, v) for k, v in self.HEADERS if k not in present]
                if no_store and b"cache-control" not in present:
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, _send)
