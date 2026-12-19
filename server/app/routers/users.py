import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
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
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password), role=body.role)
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
        user.is_active = body.is_active
    if body.password is not None:
        user.password_hash = hash_password(body.password)
    changes = body.model_dump(exclude_unset=True)
    if "password" in changes:
        changes["password"] = "***"
    audit.record(session, "user.update", user=admin, request=request, target_type="user", target_id=user.id,
                 target_title=user.email, detail=changes)
    await session.commit()
    return user
