"""业务事件：触发 Webhook 推送与数据库自动化。

接口在业务事务中调用 emit()，推送记录与后台任务随业务数据一起提交，
由 worker 异步投递，接口响应不会被外部系统拖慢。

事件类型：
  page.created / page.updated / page.deleted      页面（不含数据库记录）
  row.created  / row.updated  / row.deleted       数据库记录
  comment.created                                 评论
  file.processed                                  附件解析完成（文字提取 / OCR / 语音转写）
"""

import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import jobs
from .config import get_settings
from .models import Automation, Page, User, Webhook, WebhookDelivery

EVENTS = [
    "page.created", "page.updated", "page.deleted",
    "row.created", "row.updated", "row.deleted",
    "comment.created", "file.processed",
]


def page_url(page_id: uuid.UUID | str) -> str:
    base = get_settings().public_url.rstrip("/")
    return f"{base}/p/{page_id}" if base else f"/p/{page_id}"


def page_payload(page: Page) -> dict:
    data = {
        "id": str(page.id),
        "kind": page.kind,
        "title": page.title,
        "icon": page.icon,
        "parent_id": str(page.parent_id) if page.parent_id else None,
        "url": page_url(page.id),
        "updated_at": (page.updated_at or datetime.now(UTC)).isoformat(),
    }
    if page.kind == "row":
        data["properties"] = page.properties or {}
    return data


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(24)


def url_allowed(url: str) -> bool:
    if not url.startswith(("http://", "https://")):
        return False
    prefixes = [p.strip() for p in get_settings().webhook_allowed_prefixes.split(",") if p.strip()]
    return not prefixes or any(url.startswith(p) for p in prefixes)


async def _ancestors(session: AsyncSession, page_id: uuid.UUID | None) -> set[uuid.UUID]:
    """页面自身及全部上级页面的 id。"""
    out: set[uuid.UUID] = set()
    current = page_id
    while current is not None and current not in out and len(out) < 100:
        out.add(current)
        current = await session.scalar(select(Page.parent_id).where(Page.id == current))
    return out


async def emit(
    session: AsyncSession,
    event: str,
    *,
    page_id: uuid.UUID | None,
    data: dict,
    actor: User | None = None,
) -> None:
    hooks = list((await session.execute(select(Webhook).where(Webhook.enabled.is_(True)))).scalars())
    hooks = [h for h in hooks if event in (h.events or [])]
    if not hooks:
        return
    scope = await _ancestors(session, page_id) if any(h.root_page_id for h in hooks) else set()
    body = {
        "event": event,
        "occurred_at": datetime.now(UTC).isoformat(),
        "actor": {"id": str(actor.id), "name": actor.name, "email": actor.email} if actor else None,
        "data": data,
    }
    for h in hooks:
        if h.root_page_id and h.root_page_id not in scope:
            continue
        delivery = WebhookDelivery(id=uuid.uuid4(), webhook_id=h.id, event=event, payload=body, status="pending", attempts=0)
        session.add(delivery)
        jobs.enqueue(session, "webhook.deliver", {"delivery_id": str(delivery.id)}, max_attempts=5)


async def row_event(
    session: AsyncSession,
    event: str,
    row: Page,
    *,
    actor: User | None,
    changed: list[str] | None = None,
    before: dict | None = None,
    from_automation: bool = False,
) -> None:
    """记录的增删改：推送 Webhook，并在需要时排队执行该数据库的自动化。"""
    data = page_payload(row)
    data["database_id"] = str(row.parent_id)
    if changed is not None:
        data["changed"] = changed
    await emit(session, f"row.{event}", page_id=row.id, data=data, actor=actor)
    if event != "deleted":
        from . import semantic

        await semantic.schedule_page(session, row.id)
    # 自动化执行产生的修改不会再次触发自动化，避免死循环
    if from_automation or event == "deleted":
        return
    has_rules = await session.scalar(
        select(Automation.id).where(Automation.database_id == row.parent_id, Automation.enabled.is_(True)).limit(1)
    )
    if has_rules:
        jobs.enqueue(session, "automation.run", {
            "row_id": str(row.id),
            "event": event,
            "changed": changed or [],
            "before": before or {},
            "actor_id": str(actor.id) if actor else None,
        })
