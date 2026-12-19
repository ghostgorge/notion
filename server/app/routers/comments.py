"""页面评论与通知。"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events, pagesvc
from ..db import get_session
from ..models import Comment, Notification, Page, User
from ..permissions import at_least, page_level, require, subject_for
from ..schemas import CommentIn, CommentOut, CommentUpdate, NotificationOut
from ..security import current_user

router = APIRouter(prefix="/api", tags=["comments"])


@router.get("/pages/{page_id}/comments", response_model=list[CommentOut])
async def list_comments(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "view")
    rows = await session.execute(select(Comment).where(Comment.page_id == page_id).order_by(Comment.created_at))
    return rows.scalars().all()


async def _notify(session: AsyncSession, user_id: uuid.UUID, type_: str, page_id: uuid.UUID, actor: User, body: str) -> None:
    if user_id == actor.id:
        return
    target = await session.get(User, user_id)
    if target is None or not target.is_active:
        return
    # 只通知有权查看该页面的人
    if not at_least(await page_level(session, await subject_for(session, target), page_id), "view"):
        return
    session.add(Notification(user_id=user_id, type=type_, page_id=page_id, actor_id=actor.id, body=body[:500]))


@router.post("/pages/{page_id}/comments", response_model=CommentOut, status_code=201)
async def add_comment(
    page_id: uuid.UUID, body: CommentIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "comment")
    parent = None
    if body.parent_id is not None:
        parent = await session.get(Comment, body.parent_id)
        if parent is None or parent.page_id != page_id:
            raise HTTPException(400, "回复的评论不存在")
        if parent.parent_id is not None:  # 只有一层回复：回复的回复挂到根评论下
            parent = await session.get(Comment, parent.parent_id)
    comment = Comment(page_id=page_id, parent_id=parent.id if parent else None, user_id=user.id, body=body.body)
    session.add(comment)
    notified = set()
    for uid in body.mentions:
        if uid not in notified:
            notified.add(uid)
            await _notify(session, uid, "mention", page_id, user, body.body)
    if parent is not None:
        # 通知根评论作者及参与讨论的人
        participants = set((await session.execute(select(Comment.user_id).where(Comment.id == parent.id) .union(select(Comment.user_id).where(Comment.parent_id == parent.id)))).scalars())
        for uid in participants - notified - {None}:
            notified.add(uid)
            await _notify(session, uid, "reply", page_id, user, body.body)
    await session.flush()
    page = await session.get(Page, page_id)
    await events.emit(session, "comment.created", page_id=page_id, actor=user, data={
        "id": str(comment.id), "page_id": str(page_id), "page_title": page.title if page else "",
        "parent_id": str(comment.parent_id) if comment.parent_id else None, "body": comment.body,
        "url": events.page_url(page_id),
    })
    await session.commit()
    await session.refresh(comment)
    return comment


async def _comment(session: AsyncSession, comment_id: uuid.UUID) -> Comment:
    comment = await session.get(Comment, comment_id)
    if comment is None:
        raise HTTPException(404, "评论不存在")
    return comment


@router.patch("/comments/{comment_id}", response_model=CommentOut)
async def update_comment(
    comment_id: uuid.UUID, body: CommentUpdate, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    comment = await _comment(session, comment_id)
    await require(session, user, comment.page_id, "comment")
    if body.body is not None:
        if comment.user_id != user.id:
            raise HTTPException(403, "只能修改自己的评论")
        comment.body = body.body
        comment.updated_at = datetime.now(UTC)
    if body.resolved is not None:
        if comment.parent_id is not None:
            raise HTTPException(400, "只能解决整条讨论")
        comment.resolved_at = datetime.now(UTC) if body.resolved else None
    await session.commit()
    await session.refresh(comment)
    return comment


@router.delete("/comments/{comment_id}", status_code=204)
async def delete_comment(comment_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    comment = await _comment(session, comment_id)
    level = await require(session, user, comment.page_id, "comment")
    if comment.user_id != user.id and level != "full":
        raise HTTPException(403, "只能删除自己的评论")
    await session.delete(comment)  # 回复随根评论级联删除
    await session.commit()


# ------------------------------------------------------------------ 通知


@router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(
    unread: bool = False,
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    q = (
        select(Notification, Page.title)
        .join(Page, Page.id == Notification.page_id, isouter=True)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    if unread:
        q = q.where(Notification.read_at.is_(None))
    out = []
    for n, title in (await session.execute(q)).all():
        item = NotificationOut.model_validate(n)
        item.page_title = title or ""
        out.append(item)
    return out


@router.get("/notifications/unread-count")
async def unread_count(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    count = await session.scalar(
        select(func.count()).select_from(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    )
    return {"count": count}


class ReadIn(BaseModel):
    ids: list[uuid.UUID] | None = None  # 为空表示全部标为已读


@router.post("/notifications/read", status_code=204)
async def mark_read(body: ReadIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    q = update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if body.ids:
        q = q.where(Notification.id.in_(body.ids))
    await session.execute(q.values(read_at=datetime.now(UTC)))
    await session.commit()
