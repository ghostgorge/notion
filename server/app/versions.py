"""页面历史版本的保存与清理（接口服务和协同服务共用）。"""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Page, PageVersion
from .ydoc_utils import doc_from_state, extract_text

KEEP_PER_PAGE = 200


async def snapshot(
    session: AsyncSession, page_id: uuid.UUID, state: bytes | None, kind: str = "auto", user_id: uuid.UUID | None = None
) -> PageVersion | None:
    """保存一个版本。内容与上一个版本相同则跳过（返回 None）。调用方负责 commit。"""
    if not state:
        return None
    page = await session.get(Page, page_id)
    if page is None:
        return None
    text = extract_text(doc_from_state(state))
    last = await session.scalar(
        select(PageVersion).where(PageVersion.page_id == page_id).order_by(PageVersion.created_at.desc()).limit(1)
    )
    if kind == "auto" and last is not None and last.text == text and last.title == page.title:
        return None
    version = PageVersion(page_id=page_id, ydoc=state, title=page.title, text=text, kind=kind, created_by=user_id)
    session.add(version)
    await session.flush()
    await prune(session, page_id)
    return version


async def prune(session: AsyncSession, page_id: uuid.UUID, keep: int = KEEP_PER_PAGE) -> None:
    """只保留最近的若干个版本（手动保存的版本不会被自动清理）。"""
    old = (
        select(PageVersion.id)
        .where(PageVersion.page_id == page_id, PageVersion.kind != "manual")
        .order_by(PageVersion.created_at.desc())
        .offset(keep)
    )
    await session.execute(delete(PageVersion).where(PageVersion.id.in_(old)))
