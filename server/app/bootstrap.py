import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import User
from .security import hash_password

log = logging.getLogger("weimian")


async def ensure_admin(session: AsyncSession) -> None:
    """数据库里还没有任何用户时，按环境变量创建初始管理员。"""
    settings = get_settings()
    if not settings.admin_email or not settings.admin_password:
        return
    count = await session.scalar(select(func.count()).select_from(User))
    if count:
        return
    session.add(
        User(
            email=settings.admin_email.strip().lower(),
            name=settings.admin_name,
            password_hash=hash_password(settings.admin_password),
            role="admin",
        )
    )
    await session.commit()
    log.info("已创建初始管理员 %s", settings.admin_email)
