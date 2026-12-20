"""管理后台：运营概览、组织安全设置、授权许可。"""

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit, license, orgsettings, seats
from ..config import get_settings
from ..db import get_session
from ..models import AuditLog, File, Job, LoginThrottle, Page, ShareLink, User
from ..passwords import policy_text
from ..security import admin_user

router = APIRouter(prefix="/api/admin", tags=["admin"])


async def _count(session: AsyncSession, stmt) -> int:
    return int(await session.scalar(stmt) or 0)


@router.get("/overview")
async def overview(_: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    now = datetime.now(UTC)
    week = now - timedelta(days=7)
    users = select(func.count()).select_from(User)
    pages = select(func.count()).select_from(Page).where(Page.deleted_at.is_(None))
    jobs = dict((await session.execute(select(Job.status, func.count()).group_by(Job.status))).all())
    files_count, files_bytes = (await session.execute(select(func.count(), func.coalesce(func.sum(File.size), 0)))).one()
    lic = await seats.license_status(session)
    locked = await _count(session, select(func.count()).select_from(LoginThrottle)
                          .where(LoginThrottle.locked_until > now, LoginThrottle.key.like("acct:%")))
    daily = (await session.execute(
        select(func.date_trunc("day", AuditLog.at).label("d"), func.count(func.distinct(AuditLog.user_id)))
        .where(AuditLog.at > now - timedelta(days=14), AuditLog.user_id.is_not(None))
        .group_by("d").order_by("d")
    )).all()
    return {
        "users": {
            "total": await _count(session, users),
            "active": await _count(session, users.where(User.is_active.is_(True))),
            "admins": await _count(session, users.where(User.role == "admin", User.is_active.is_(True))),
            "seen_7d": await _count(session, users.where(User.last_login_at > week)),
            "mfa_enabled": await _count(session, users.where(User.totp_enabled.is_(True))),
            "locked": locked,
        },
        "content": {
            "pages": await _count(session, pages),
            "docs": await _count(session, pages.where(Page.kind == "doc")),
            "databases": await _count(session, pages.where(Page.kind == "database")),
            "created_7d": await _count(session, pages.where(Page.created_at > week)),
            "edited_7d": await _count(session, pages.where(Page.updated_at > week)),
        },
        "files": {"count": int(files_count), "bytes": int(files_bytes)},
        "jobs": {"queued": jobs.get("queued", 0), "running": jobs.get("running", 0), "failed": jobs.get("failed", 0)},
        "shares": {"active": await _count(session, select(func.count()).select_from(ShareLink).where(
            ShareLink.revoked_at.is_(None), (ShareLink.expires_at.is_(None)) | (ShareLink.expires_at > now)))},
        "activity": [{"day": d.date().isoformat(), "users": n} for d, n in daily],
        "license": lic,
        "version": get_settings().app_version,
    }


class OrgSettingsIn(BaseModel):
    watermark_enabled: bool | None = None
    watermark_text: str | None = Field(default=None, max_length=100)
    mfa_required: Literal["none", "admins", "all"] | None = None
    share_enabled: bool | None = None
    share_max_days: int | None = Field(default=None, ge=0, le=3650)
    share_require_password: bool | None = None


def _public_settings(values: dict) -> dict:
    out = {k: v for k, v in values.items() if k != "license"}
    out["password_policy"] = policy_text()
    return out


@router.get("/settings")
async def get_settings_(_: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    return _public_settings(await orgsettings.load(session, fresh=True))


@router.put("/settings")
async def put_settings(
    body: OrgSettingsIn, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)
):
    changes = body.model_dump(exclude_none=True)
    if changes.get("mfa_required", "none") != "none" and not admin.totp_enabled and admin.auth_source == "local":
        raise HTTPException(400, "请先为自己的账号启用双因素认证，再要求其他人启用")
    values = await orgsettings.save(session, changes, admin.id)
    audit.record(session, "settings.update", user=admin, request=request, detail=changes)
    await session.commit()
    return _public_settings(values)


class LicenseIn(BaseModel):
    license: str = Field(max_length=8000)


@router.get("/license")
async def get_license(_: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    return await seats.license_status(session)


@router.put("/license")
async def put_license(
    body: LicenseIn, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)
):
    text = body.license.strip()
    if text:
        try:
            lic = license.parse(text)
        except license.LicenseError as exc:
            raise HTTPException(400, str(exc)) from exc
        if lic.expired:
            raise HTTPException(400, "该授权许可已过期")
        detail = {"customer": lic.customer, "edition": lic.edition, "seats": lic.seats, "license_id": lic.license_id}
    else:
        detail = {"removed": True}
    await orgsettings.save(session, {"license": text}, admin.id)
    audit.record(session, "license.update", user=admin, request=request, detail=detail)
    await session.commit()
    return await seats.license_status(session)
