from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import get_session
from ..models import User
from ..schemas import LoginIn, LoginOut, MeUpdate, UserOut
from ..security import COOKIE_NAME, create_token, current_user, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=LoginOut)
async def login(body: LoginIn, response: Response, session: AsyncSession = Depends(get_session)):
    email = body.email.strip().lower()
    user = (await session.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(400, "邮箱或密码错误")
    if not user.is_active:
        raise HTTPException(403, "账号已停用，请联系管理员")
    user.last_login_at = datetime.now(UTC)
    await session.commit()

    settings = get_settings()
    token = create_token(user.id)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.token_expire_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return LoginOut(token=token, user=UserOut.model_validate(user))


@router.post("/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(current_user)):
    return user


@router.patch("/me", response_model=UserOut)
async def update_me(body: MeUpdate, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    user = await session.merge(user)
    if body.name is not None:
        user.name = body.name.strip()
    if body.new_password is not None:
        if not body.old_password or not verify_password(body.old_password, user.password_hash):
            raise HTTPException(400, "原密码错误")
        user.password_hash = hash_password(body.new_password)
    await session.commit()
    return user
