"""开放接口：个人 API 令牌、Webhook（管理员）、审计日志（管理员）。"""

import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit, events, jobs
from ..db import get_session
from ..models import ApiToken, AuditLog, Page, User, Webhook, WebhookDelivery
from ..security import admin_user, current_user, new_api_token, session_user

router = APIRouter(prefix="/api", tags=["integrations"])

MAX_TOKENS = 20


# ------------------------------------------------------------------ API 令牌


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scope: str = Field(default="read", pattern="^(read|write)$")
    expires_days: int | None = Field(default=None, ge=1, le=3650)


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    scope: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None


class TokenCreated(TokenOut):
    token: str


@router.get("/tokens", response_model=list[TokenOut])
async def list_tokens(user: User = Depends(session_user), session: AsyncSession = Depends(get_session)):
    rows = await session.execute(
        select(ApiToken).where(ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None)).order_by(ApiToken.created_at.desc())
    )
    return rows.scalars().all()


@router.post("/tokens", response_model=TokenCreated, status_code=201)
async def create_token(body: TokenIn, request: Request, user: User = Depends(session_user), session: AsyncSession = Depends(get_session)):
    count = await session.scalar(
        select(func.count()).select_from(ApiToken).where(ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None))
    )
    if count >= MAX_TOKENS:
        raise HTTPException(400, f"每人最多 {MAX_TOKENS} 个有效令牌")
    raw, prefix, digest = new_api_token()
    token = ApiToken(
        user_id=user.id, name=body.name.strip(), prefix=prefix, token_hash=digest, scope=body.scope,
        expires_at=datetime.now(UTC) + timedelta(days=body.expires_days) if body.expires_days else None,
    )
    session.add(token)
    await session.flush()
    audit.record(session, "token.create", user=user, request=request, target_type="token", target_id=token.id,
                 target_title=token.name, detail={"scope": body.scope, "expires_days": body.expires_days})
    await session.commit()
    await session.refresh(token)
    return TokenCreated(**TokenOut.model_validate(token).model_dump(), token=raw)


@router.delete("/tokens/{token_id}", status_code=204)
async def revoke_token(token_id: uuid.UUID, request: Request, user: User = Depends(session_user), session: AsyncSession = Depends(get_session)):
    token = await session.get(ApiToken, token_id)
    if token is None or (token.user_id != user.id and user.role != "admin"):
        raise HTTPException(404, "令牌不存在")
    token.revoked_at = datetime.now(UTC)
    audit.record(session, "token.revoke", user=user, request=request, target_type="token", target_id=token.id, target_title=token.name)
    await session.commit()


# ------------------------------------------------------------------ Webhook


class WebhookIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=8, max_length=1000)
    events: list[str] = Field(min_length=1)
    root_page_id: uuid.UUID | None = None
    enabled: bool = True


class WebhookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    url: str
    events: list[str]
    root_page_id: uuid.UUID | None
    enabled: bool
    created_at: datetime
    secret: str = ""


class DeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event: str
    status: str
    attempts: int
    response_status: int | None
    response_body: str | None
    created_at: datetime
    delivered_at: datetime | None
    payload: dict


async def _validate_hook(session: AsyncSession, body: WebhookIn) -> None:
    bad = [e for e in body.events if e not in events.EVENTS]
    if bad:
        raise HTTPException(400, f"不支持的事件：{', '.join(bad)}")
    if not events.url_allowed(body.url):
        raise HTTPException(400, "推送地址必须以 http:// 或 https:// 开头，且在管理员允许的范围内（WEBHOOK_ALLOWED_PREFIXES）")
    if body.root_page_id is not None:
        page = await session.get(Page, body.root_page_id)
        if page is None or page.deleted_at is not None:
            raise HTTPException(400, "限定的页面不存在")


@router.get("/webhooks/events")
async def webhook_events(_: User = Depends(current_user)):
    return events.EVENTS


@router.get("/webhooks", response_model=list[WebhookOut])
async def list_webhooks(_: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    return (await session.execute(select(Webhook).order_by(Webhook.created_at))).scalars().all()


@router.post("/webhooks", response_model=WebhookOut, status_code=201)
async def create_webhook(body: WebhookIn, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    await _validate_hook(session, body)
    hook = Webhook(name=body.name.strip(), url=body.url.strip(), secret=events.new_secret(), events=sorted(set(body.events)),
                   root_page_id=body.root_page_id, enabled=body.enabled, created_by=admin.id)
    session.add(hook)
    await session.flush()
    audit.record(session, "webhook.create", user=admin, request=request, target_type="webhook", target_id=hook.id,
                 target_title=hook.name, detail={"url": hook.url, "events": hook.events})
    await session.commit()
    await session.refresh(hook)
    return hook


async def _hook(session: AsyncSession, hook_id: uuid.UUID) -> Webhook:
    hook = await session.get(Webhook, hook_id)
    if hook is None:
        raise HTTPException(404, "Webhook 不存在")
    return hook


@router.put("/webhooks/{hook_id}", response_model=WebhookOut)
async def update_webhook(
    hook_id: uuid.UUID, body: WebhookIn, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)
):
    hook = await _hook(session, hook_id)
    await _validate_hook(session, body)
    hook.name, hook.url, hook.events = body.name.strip(), body.url.strip(), sorted(set(body.events))
    hook.root_page_id, hook.enabled = body.root_page_id, body.enabled
    audit.record(session, "webhook.update", user=admin, request=request, target_type="webhook", target_id=hook.id,
                 target_title=hook.name, detail={"url": hook.url, "events": hook.events, "enabled": hook.enabled})
    await session.commit()
    await session.refresh(hook)
    return hook


@router.post("/webhooks/{hook_id}/rotate-secret", response_model=WebhookOut)
async def rotate_secret(hook_id: uuid.UUID, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    hook = await _hook(session, hook_id)
    hook.secret = events.new_secret()
    audit.record(session, "webhook.rotate_secret", user=admin, request=request, target_type="webhook", target_id=hook.id, target_title=hook.name)
    await session.commit()
    await session.refresh(hook)
    return hook


@router.delete("/webhooks/{hook_id}", status_code=204)
async def delete_webhook(hook_id: uuid.UUID, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    hook = await _hook(session, hook_id)
    audit.record(session, "webhook.delete", user=admin, request=request, target_type="webhook", target_id=hook.id, target_title=hook.name)
    await session.delete(hook)
    await session.commit()


@router.post("/webhooks/{hook_id}/test", response_model=DeliveryOut, status_code=201)
async def test_webhook(hook_id: uuid.UUID, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    hook = await _hook(session, hook_id)
    delivery = WebhookDelivery(id=uuid.uuid4(), webhook_id=hook.id, event="ping", status="pending", attempts=0, payload={
        "event": "ping", "occurred_at": datetime.now(UTC).isoformat(),
        "actor": {"id": str(admin.id), "name": admin.name, "email": admin.email}, "data": {"webhook": hook.name},
    })
    session.add(delivery)
    jobs.enqueue(session, "webhook.deliver", {"delivery_id": str(delivery.id)}, max_attempts=1)
    await session.commit()
    await session.refresh(delivery)
    return delivery


@router.get("/webhooks/{hook_id}/deliveries", response_model=list[DeliveryOut])
async def list_deliveries(hook_id: uuid.UUID, _: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    await _hook(session, hook_id)
    rows = await session.execute(
        select(WebhookDelivery).where(WebhookDelivery.webhook_id == hook_id).order_by(WebhookDelivery.created_at.desc()).limit(100)
    )
    return rows.scalars().all()


@router.post("/webhooks/deliveries/{delivery_id}/redeliver", response_model=DeliveryOut)
async def redeliver(delivery_id: uuid.UUID, _: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    delivery = await session.get(WebhookDelivery, delivery_id)
    if delivery is None:
        raise HTTPException(404, "推送记录不存在")
    delivery.status = "pending"
    jobs.enqueue(session, "webhook.deliver", {"delivery_id": str(delivery.id)}, max_attempts=1)
    await session.commit()
    await session.refresh(delivery)
    return delivery


# ------------------------------------------------------------------ 审计日志


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    at: datetime
    user_id: uuid.UUID | None
    user_email: str
    action: str
    target_type: str | None
    target_id: str | None
    target_title: str
    ip: str
    user_agent: str
    detail: dict


class AuditPage(BaseModel):
    total: int
    items: list[AuditOut]


def _audit_query(action: str | None, user_id: uuid.UUID | None, q: str | None, since: datetime | None, until: datetime | None):
    cond = []
    if action:
        cond.append(AuditLog.action.startswith(action) if action.endswith(".") else AuditLog.action == action)
    if user_id:
        cond.append(AuditLog.user_id == user_id)
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        cond.append(AuditLog.target_title.ilike(like) | AuditLog.user_email.ilike(like) | AuditLog.ip.ilike(like))
    if since:
        cond.append(AuditLog.at >= since)
    if until:
        cond.append(AuditLog.at < until)
    return cond


@router.get("/audit-logs", response_model=AuditPage)
async def list_audit(
    action: str | None = None,
    user_id: uuid.UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    since: datetime | None = None,
    until: datetime | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(admin_user),
    session: AsyncSession = Depends(get_session),
):
    cond = _audit_query(action, user_id, q, since, until)
    total = await session.scalar(select(func.count()).select_from(AuditLog).where(*cond))
    rows = await session.execute(select(AuditLog).where(*cond).order_by(AuditLog.at.desc()).offset(offset).limit(limit))
    return AuditPage(total=total or 0, items=list(rows.scalars()))


@router.get("/audit-logs/actions")
async def audit_actions(_: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    rows = await session.execute(select(AuditLog.action).distinct().order_by(AuditLog.action))
    return list(rows.scalars())


@router.get("/audit-logs/export")
async def export_audit(
    request: Request,
    action: str | None = None,
    user_id: uuid.UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    since: datetime | None = None,
    until: datetime | None = None,
    admin: User = Depends(admin_user),
    session: AsyncSession = Depends(get_session),
):
    cond = _audit_query(action, user_id, q, since, until)
    rows = await session.execute(select(AuditLog).where(*cond).order_by(AuditLog.at.desc()).limit(100_000))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["时间", "用户", "操作", "对象类型", "对象 ID", "对象名称", "IP", "客户端", "详情"])
    for r in rows.scalars():
        w.writerow([r.at.astimezone().strftime("%Y-%m-%d %H:%M:%S"), r.user_email, r.action, r.target_type or "", r.target_id or "",
                    r.target_title, r.ip, r.user_agent, json.dumps(r.detail, ensure_ascii=False) if r.detail else ""])
    audit.record(session, "audit.export", user=admin, request=request)
    await session.commit()
    return Response(("\ufeff" + buf.getvalue()).encode(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''audit-logs.csv"})

