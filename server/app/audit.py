"""审计日志：登录、权限变更、导出下载、管理操作等关键行为都会记录。"""

import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AuditLog, User


def client_ip(request: Request | None) -> str:
    if request is None:
        return ""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    real = request.headers.get("x-real-ip")
    if real:
        return real[:64]
    return (request.client.host if request.client else "")[:64]


def record(
    session: AsyncSession,
    action: str,
    *,
    user: User | None = None,
    request: Request | None = None,
    target_type: str | None = None,
    target_id: uuid.UUID | str | None = None,
    target_title: str = "",
    detail: dict | None = None,
    email: str | None = None,
) -> None:
    """把一条审计日志加入当前事务（随业务一起提交）。"""
    session.add(
        AuditLog(
            user_id=user.id if user else None,
            user_email=(email if email is not None else (user.email if user else ""))[:255],
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            target_title=(target_title or "")[:500],
            ip=client_ip(request),
            user_agent=(request.headers.get("user-agent", "") if request else "")[:300],
            detail=detail or {},
        )
    )
