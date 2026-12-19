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


def create_token(user_id: uuid.UUID) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(hours=settings.token_expire_hours)}
    return jwt.encode(payload, settings.secret_key, algorithm=_ALGO)


def decode_token(token: str) -> uuid.UUID | None:
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=[_ALGO])
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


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
    if token and token.startswith(API_TOKEN_PREFIX):
        user_id = await _api_token_user(request, session, token)
    else:
        user_id = decode_token(token) if token else None
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登录或登录已过期")
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "账号不存在或已停用")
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
