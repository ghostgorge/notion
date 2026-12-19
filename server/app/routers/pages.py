import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..models import Favorite, Page, PageContent, User
from ..schemas import PageCreate, PageDetail, PageMove, PageOut, PageUpdate, SearchHit
from ..security import current_user

router = APIRouter(prefix="/api", tags=["pages"])

_DESCENDANTS_SQL = text(
    """
    WITH RECURSIVE tree AS (
        SELECT id FROM pages WHERE id = :root
        UNION ALL
        SELECT p.id FROM pages p JOIN tree t ON p.parent_id = t.id
    )
    SELECT id FROM tree
    """
)

_ANCESTORS_SQL = text(
    """
    WITH RECURSIVE chain AS (
        SELECT id, parent_id, 0 AS depth FROM pages WHERE id = :id
        UNION ALL
        SELECT p.id, p.parent_id, c.depth + 1 FROM pages p JOIN chain c ON p.id = c.parent_id
    )
    SELECT id FROM chain WHERE depth > 0 ORDER BY depth DESC
    """
)


async def _descendant_ids(session: AsyncSession, root: uuid.UUID) -> list[uuid.UUID]:
    return list((await session.execute(_DESCENDANTS_SQL, {"root": root})).scalars())


async def _live_page(session: AsyncSession, page_id: uuid.UUID) -> Page:
    page = await session.get(Page, page_id)
    if page is None or page.deleted_at is not None:
        raise HTTPException(404, "页面不存在或已被删除")
    return page


async def _next_position(session: AsyncSession, parent_id: uuid.UUID | None) -> float:
    cond = Page.parent_id.is_(None) if parent_id is None else Page.parent_id == parent_id
    current = await session.scalar(select(func.max(Page.position)).where(cond, Page.deleted_at.is_(None)))
    return (current or 0) + 1


@router.get("/pages", response_model=list[PageOut])
async def list_pages(_: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """返回全部未删除页面（扁平列表），前端据 parent_id 组装成页面树。"""
    rows = await session.execute(select(Page).where(Page.deleted_at.is_(None)).order_by(Page.position))
    return rows.scalars().all()


@router.post("/pages", response_model=PageOut, status_code=201)
async def create_page(body: PageCreate, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    if body.parent_id is not None:
        await _live_page(session, body.parent_id)
    page = Page(
        parent_id=body.parent_id,
        title=body.title,
        icon=body.icon,
        position=await _next_position(session, body.parent_id),
        created_by=user.id,
        updated_by=user.id,
    )
    session.add(page)
    await session.flush()
    session.add(PageContent(page_id=page.id, text=""))
    await session.commit()
    await session.refresh(page)
    return page


@router.get("/pages/{page_id}", response_model=PageDetail)
async def get_page(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    page = await _live_page(session, page_id)
    ancestor_ids = list((await session.execute(_ANCESTORS_SQL, {"id": page_id})).scalars())
    crumbs: list[Page] = []
    if ancestor_ids:
        found = {p.id: p for p in (await session.execute(select(Page).where(Page.id.in_(ancestor_ids)))).scalars()}
        crumbs = [found[i] for i in ancestor_ids if i in found]
    fav = await session.get(Favorite, (user.id, page_id))
    detail = PageDetail.model_validate(page)
    detail.breadcrumbs = [PageOut.model_validate(c) for c in crumbs]
    detail.is_favorite = fav is not None
    return detail


@router.patch("/pages/{page_id}", response_model=PageOut)
async def update_page(
    page_id: uuid.UUID, body: PageUpdate, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    page = await _live_page(session, page_id)
    fields = body.model_dump(exclude_unset=True)
    for key, value in fields.items():
        setattr(page, key, value)
    page.updated_by = user.id
    page.updated_at = datetime.now(UTC)
    await session.commit()
    return page


@router.post("/pages/{page_id}/move", response_model=PageOut)
async def move_page(
    page_id: uuid.UUID, body: PageMove, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    page = await _live_page(session, page_id)
    if body.parent_id is not None:
        await _live_page(session, body.parent_id)
        if body.parent_id in await _descendant_ids(session, page_id):
            raise HTTPException(400, "不能把页面移动到它自己或它的子页面下")

    if body.before_id is not None:
        before = await _live_page(session, body.before_id)
        if before.parent_id != body.parent_id:
            raise HTTPException(400, "before_id 必须是目标位置下的同级页面")
        parent_cond = Page.parent_id.is_(None) if body.parent_id is None else Page.parent_id == body.parent_id
        prev = await session.scalar(
            select(func.max(Page.position)).where(
                parent_cond, Page.deleted_at.is_(None), Page.position < before.position, Page.id != page_id
            )
        )
        prev = prev if prev is not None else before.position - 1
        position = (prev + before.position) / 2
    else:
        position = await _next_position(session, body.parent_id)

    page.parent_id = body.parent_id
    page.position = position
    page.updated_by = user.id
    page.updated_at = datetime.now(UTC)
    await session.commit()
    return page


@router.delete("/pages/{page_id}", status_code=204)
async def trash_page(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """移入回收站：页面和全部子页面一起标记删除，可以整体恢复。"""
    await _live_page(session, page_id)
    ids = await _descendant_ids(session, page_id)
    now = datetime.now(UTC)
    await session.execute(
        update(Page).where(Page.id.in_(ids), Page.deleted_at.is_(None)).values(deleted_at=now, updated_by=user.id)
    )
    await session.execute(update(Page).where(Page.id == page_id).values(trash_root=True))
    await session.commit()


@router.get("/trash", response_model=list[PageOut])
async def list_trash(_: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await session.execute(
        select(Page).where(Page.deleted_at.is_not(None), Page.trash_root.is_(True)).order_by(Page.deleted_at.desc())
    )
    return rows.scalars().all()


async def _trashed_root(session: AsyncSession, page_id: uuid.UUID) -> Page:
    page = await session.get(Page, page_id)
    if page is None or page.deleted_at is None or not page.trash_root:
        raise HTTPException(404, "回收站中没有这个页面")
    return page


@router.post("/pages/{page_id}/restore", response_model=PageOut)
async def restore_page(page_id: uuid.UUID, _: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    page = await _trashed_root(session, page_id)
    deleted_at = page.deleted_at
    ids = await _descendant_ids(session, page_id)
    # 只恢复同一次删除操作中被一起删除的子页面
    await session.execute(
        update(Page).where(Page.id.in_(ids), Page.deleted_at == deleted_at).values(deleted_at=None, trash_root=False)
    )
    if page.parent_id is not None:
        parent = await session.get(Page, page.parent_id)
        if parent is None or parent.deleted_at is not None:
            page.parent_id = None  # 原父页面已不在，恢复到顶层
            page.position = await _next_position(session, None)
    await session.commit()
    await session.refresh(page)
    return page


@router.delete("/pages/{page_id}/permanent", status_code=204)
async def delete_permanently(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    page = await _trashed_root(session, page_id)
    if user.role != "admin" and page.created_by != user.id:
        raise HTTPException(403, "只有创建者或管理员可以彻底删除")
    await session.execute(delete(Page).where(Page.id == page_id))  # 子页面通过外键级联删除
    await session.commit()


@router.get("/favorites", response_model=list[PageOut])
async def list_favorites(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await session.execute(
        select(Page)
        .join(Favorite, Favorite.page_id == Page.id)
        .where(Favorite.user_id == user.id, Page.deleted_at.is_(None))
        .order_by(Favorite.created_at)
    )
    return rows.scalars().all()


@router.put("/pages/{page_id}/favorite", status_code=204)
async def add_favorite(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await _live_page(session, page_id)
    if await session.get(Favorite, (user.id, page_id)) is None:
        session.add(Favorite(user_id=user.id, page_id=page_id))
        await session.commit()


@router.delete("/pages/{page_id}/favorite", status_code=204)
async def remove_favorite(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await session.execute(delete(Favorite).where(Favorite.user_id == user.id, Favorite.page_id == page_id))
    await session.commit()


def _snippet(content: str, q: str, width: int = 60) -> str:
    idx = content.lower().find(q.lower())
    if idx < 0:
        return content[: width * 2]
    start = max(0, idx - width)
    return ("…" if start else "") + content[start : idx + len(q) + width].replace("\n", " ")


@router.get("/search", response_model=list[SearchHit])
async def search(
    q: str = Query(min_length=1, max_length=200),
    _: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = await session.execute(
        select(Page, PageContent.text)
        .join(PageContent, PageContent.page_id == Page.id, isouter=True)
        .where(Page.deleted_at.is_(None), or_(Page.title.ilike(pattern), PageContent.text.ilike(pattern)))
        .order_by(Page.updated_at.desc())
        .limit(30)
    )
    return [
        SearchHit(id=p.id, title=p.title, icon=p.icon, snippet=_snippet(body or "", q), updated_at=p.updated_at)
        for p, body in rows.all()
    ]
