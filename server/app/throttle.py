"""登录防暴力破解：按账号、按来源 IP 分别累计失败次数，达到阈值后锁定一段时间。

计数放在 PostgreSQL 中，多个 API 进程、多台服务器共享，不需要额外的 Redis。
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import LoginThrottle


def keys(email: str, ip: str) -> list[tuple[str, int]]:
    s = get_settings()
    out = [(f"acct:{email.lower()[:255]}", s.login_max_failures)]
    if ip:
        out.append((f"ip:{ip}", s.login_ip_max_failures))
    return out


async def locked_minutes(session: AsyncSession, email: str, ip: str) -> int:
    """返回剩余锁定分钟数，0 表示未锁定。"""
    now = datetime.now(UTC)
    names = [k for k, _ in keys(email, ip)]
    rows = (await session.execute(select(LoginThrottle).where(LoginThrottle.key.in_(names)))).scalars().all()
    remaining = [r.locked_until - now for r in rows if r.locked_until and r.locked_until > now]
    if not remaining:
        return 0
    return max(1, int(max(remaining).total_seconds() // 60) + 1)


async def record_failure(session: AsyncSession, email: str, ip: str) -> bool:
    """记录一次失败；返回 True 表示本次触发了锁定。"""
    s = get_settings()
    now = datetime.now(UTC)
    window = timedelta(minutes=s.login_window_minutes)
    locked = False
    for key, limit in keys(email, ip):
        row = await session.get(LoginThrottle, key, with_for_update=True)
        if row is None:
            row = LoginThrottle(key=key, failures=0, window_start=now)
            session.add(row)
        if now - row.window_start > window or (row.locked_until and row.locked_until <= now):
            row.failures, row.window_start, row.locked_until = 0, now, None
        row.failures += 1
        if row.failures >= limit and limit > 0:
            row.locked_until = now + timedelta(minutes=s.login_lock_minutes)
            locked = True
    return locked


async def clear(session: AsyncSession, email: str) -> None:
    await session.execute(delete(LoginThrottle).where(LoginThrottle.key == f"acct:{email.lower()[:255]}"))


async def unlock(session: AsyncSession, email: str) -> None:
    await clear(session, email)
