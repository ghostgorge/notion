"""座席检查：启用账号数不能超过授权许可的座席数。"""

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import license, orgsettings
from .models import User


async def active_users(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0)


async def license_status(session: AsyncSession) -> dict:
    return license.status(await orgsettings.get(session, "license"), await active_users(session))


async def ensure_seat(session: AsyncSession) -> None:
    """再启用一个账号前调用；座席已满时抛出 403。"""
    left = license.seats_left(await license_status(session))
    if left is not None and left <= 0:
        raise HTTPException(403, "授权座席已满，请停用不再使用的账号或联系供应商扩容")
