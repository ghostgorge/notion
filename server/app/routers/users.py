import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datetime import UTC, datetime

from .. import audit, passwords, seats, throttle
from ..db import get_session
from ..models import User
from ..schemas import UserCreate, UserOut, UserUpdate
from ..security import admin_user, current_user, hash_password

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserOut])
async def list_users(_: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await session.execute(select(User).order_by(User.created_at))
    return rows.scalars().all()


@router.post("", response_model=UserOut, status_code=201)
async def create_user(
    body: UserCreate, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)
):
    email = body.email.strip().lower()
    exists = await session.scalar(select(func.count()).select_from(User).where(func.lower(User.email) == email))
    if exists:
        raise HTTPException(409, "该邮箱已被使用")
    passwords.check(body.password, email)
    await seats.ensure_seat(session)
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password), role=body.role,
                password_changed_at=datetime.now(UTC))
    session.add(user)
    await session.flush()
    audit.record(session, "user.create", user=admin, request=request, target_type="user", target_id=user.id,
                 target_title=user.email, detail={"role": user.role})
    await session.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID,
    body: UserUpdate,
    request: Request,
    admin: User = Depends(admin_user),
    session: AsyncSession = Depends(get_session),
):
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "用户不存在")
    if user.id == admin.id and (body.role == "member" or body.is_active is False):
        raise HTTPException(400, "不能降级或停用自己的管理员账号")
    if body.name is not None:
        user.name = body.name.strip()
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        if body.is_active and not user.is_active:
            await seats.ensure_seat(session)
        user.is_active = body.is_active
    if body.password is not None:
        passwords.check(body.password, user.email)
        user.password_hash = hash_password(body.password)
        user.password_changed_at = datetime.now(UTC)
        user.token_version = (user.token_version or 0) + 1
    changes = body.model_dump(exclude_unset=True)
    if "password" in changes:
        changes["password"] = "***"
    audit.record(session, "user.update", user=admin, request=request, target_type="user", target_id=user.id,
                 target_title=user.email, detail=changes)
    await session.commit()
    return user


async def _target(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "用户不存在")
    return user


@router.post("/{user_id}/revoke-sessions", status_code=204)
async def revoke_sessions(
    user_id: uuid.UUID, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)
):
    """强制下线：该账号已签发的登录令牌全部失效。"""
    user = await _target(session, user_id)
    user.token_version = (user.token_version or 0) + 1
    audit.record(session, "user.revoke_sessions", user=admin, request=request, target_type="user",
                 target_id=user.id, target_title=user.email)
    await session.commit()


@router.post("/{user_id}/reset-2fa", status_code=204)
async def reset_mfa(
    user_id: uuid.UUID, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)
):
    """手机丢失等情况下，由管理员关闭该账号的双因素认证。"""
    user = await _target(session, user_id)
    user.totp_enabled, user.totp_secret, user.totp_recovery = False, None, None
    user.token_version = (user.token_version or 0) + 1
    audit.record(session, "user.reset_2fa", user=admin, request=request, target_type="user",
                 target_id=user.id, target_title=user.email)
    await session.commit()


@router.post("/{user_id}/unlock", status_code=204)
async def unlock_user(
    user_id: uuid.UUID, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)
):
    """解除登录失败导致的锁定。"""
    user = await _target(session, user_id)
    await throttle.unlock(session, user.email)
    audit.record(session, "user.unlock", user=admin, request=request, target_type="user",
                 target_id=user.id, target_title=user.email)
    await session.commit()
