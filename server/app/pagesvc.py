"""页面相关的公共逻辑：创建页面（文档 / 数据库 / 模板）、位置计算、层级查询、输出组装。"""

import copy
import uuid

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from . import collab_client, links
from .content import json_to_doc, markdown_to_json
from .dbschema import default_schema, validate_schema
from .models import DatabaseView, Page, PageContent, PagePermission, User
from .permissions import Resolver
from .schemas import PageOut
from .templates import DATABASE_TEMPLATES, DOC_TEMPLATES
from .ydoc_utils import doc_from_state, extract_text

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


async def descendant_ids(session: AsyncSession, root: uuid.UUID) -> list[uuid.UUID]:
    return list((await session.execute(_DESCENDANTS_SQL, {"root": root})).scalars())


async def ancestor_ids(session: AsyncSession, page_id: uuid.UUID) -> list[uuid.UUID]:
    return list((await session.execute(_ANCESTORS_SQL, {"id": page_id})).scalars())


async def live_page(session: AsyncSession, page_id: uuid.UUID) -> Page:
    page = await session.get(Page, page_id)
    if page is None or page.deleted_at is not None:
        raise HTTPException(404, "页面不存在或已被删除")
    return page


async def next_position(session: AsyncSession, parent_id: uuid.UUID | None) -> float:
    cond = Page.parent_id.is_(None) if parent_id is None else Page.parent_id == parent_id
    current = await session.scalar(select(func.max(Page.position)).where(cond, Page.deleted_at.is_(None)))
    return (current or 0) + 1


def page_out(page: Page, resolver: Resolver | None = None, level: str | None = None) -> PageOut:
    out = PageOut.model_validate(page)
    if resolver is not None:
        out.my_level = resolver.level(page.id)
        out.is_private = resolver.is_private(page.id)
    elif level is not None:
        out.my_level = level
    return out


def set_content(session: AsyncSession, page_id: uuid.UUID, nodes: list[dict] | None, ydoc: bytes | None = None):
    """为新建页面写入初始正文（此时还没有人在编辑，直接写库）。返回 Yjs 文档（没有正文时为 None）。"""
    if ydoc is not None:
        doc = doc_from_state(ydoc)
        session.add(PageContent(page_id=page_id, ydoc=ydoc, text=extract_text(doc)))
        return doc
    if nodes:
        doc = json_to_doc(nodes)
        session.add(PageContent(page_id=page_id, ydoc=doc.get_update(), text=extract_text(doc)))
        return doc
    session.add(PageContent(page_id=page_id, text=""))
    return None


async def new_page(
    session: AsyncSession,
    user: User,
    *,
    parent_id: uuid.UUID | None,
    title: str = "",
    icon: str | None = None,
    kind: str = "doc",
    nodes: list[dict] | None = None,
    ydoc: bytes | None = None,
    private: bool = False,
    db_schema: dict | None = None,
    properties: dict | None = None,
    position: float | None = None,
) -> Page:
    page = Page(
        parent_id=parent_id,
        title=title,
        icon=icon,
        kind=kind,
        position=position if position is not None else await next_position(session, parent_id),
        created_by=user.id,
        updated_by=user.id,
        db_schema=db_schema,
        properties=properties or {},
        share_mode="custom" if private else "inherit",
    )
    session.add(page)
    await session.flush()
    if private:
        session.add(PagePermission(page_id=page.id, subject_type="user", subject_id=user.id, level="full"))
    doc = set_content(session, page.id, nodes, ydoc)
    if doc is not None:
        await links.sync_doc(session, page.id, doc)
    return page


async def new_database(
    session: AsyncSession,
    user: User,
    *,
    parent_id: uuid.UUID | None,
    title: str = "",
    icon: str | None = None,
    private: bool = False,
    schema: dict | None = None,
    views: list[dict] | None = None,
    rows: list[dict] | None = None,
    ydoc: bytes | None = None,
) -> Page:
    schema = validate_schema(schema or default_schema())
    page = await new_page(
        session, user, parent_id=parent_id, title=title, icon=icon, kind="database", private=private, db_schema=schema, ydoc=ydoc
    )
    for i, v in enumerate(views or [{"name": "表格", "type": "table", "config": {}}]):
        session.add(DatabaseView(database_id=page.id, name=v["name"], type=v["type"], config=v.get("config") or {}, position=i + 1))
    for i, r in enumerate(rows or []):
        await new_page(
            session,
            user,
            parent_id=page.id,
            title=r.get("title", ""),
            icon=r.get("icon"),
            kind="row",
            properties=r.get("properties") or {},
            nodes=r.get("nodes"),
            ydoc=r.get("ydoc"),
            position=i + 1,
        )
    return page


async def latest_state(session: AsyncSession, page_id: uuid.UUID) -> bytes | None:
    """取页面正文的最新状态（先请协同服务把内存中的内容写回）。"""
    await collab_client.flush(page_id)
    content = await session.get(PageContent, page_id)
    if content is not None:
        await session.refresh(content)
    return content.ydoc if content else None


async def from_template(
    session: AsyncSession,
    user: User,
    template: str,
    *,
    parent_id: uuid.UUID | None,
    title: str = "",
    icon: str | None = None,
    private: bool = False,
    check_view=None,
) -> Page:
    """从模板创建页面。template 为 "builtin:<标识>" 或模板页面 id。"""
    if template.startswith("builtin:"):
        key = template.removeprefix("builtin:")
        if key in DOC_TEMPLATES:
            t = DOC_TEMPLATES[key]
            return await new_page(
                session, user, parent_id=parent_id, title=title or t["name"], icon=icon or t["icon"],
                nodes=markdown_to_json(t["markdown"]), private=private,
            )
        if key in DATABASE_TEMPLATES:
            t = DATABASE_TEMPLATES[key]
            built = t["build"]()
            return await new_database(
                session, user, parent_id=parent_id, title=title or t["name"], icon=icon or t["icon"], private=private,
                schema=built["schema"], views=built["views"], rows=built["rows"],
            )
        raise HTTPException(404, "模板不存在")

    try:
        source_id = uuid.UUID(template)
    except ValueError:
        raise HTTPException(400, "模板标识不正确") from None
    source = await live_page(session, source_id)
    if check_view is not None:
        await check_view(source_id)
    if source.kind == "row":
        raise HTTPException(400, "数据库记录不能作为模板")
    title = title or source.title
    icon = icon or source.icon
    state = await latest_state(session, source.id)
    if source.kind == "database":
        views = (await session.execute(select(DatabaseView).where(DatabaseView.database_id == source.id).order_by(DatabaseView.position))).scalars()
        rows = (
            await session.execute(
                select(Page).where(Page.parent_id == source.id, Page.kind == "row", Page.deleted_at.is_(None)).order_by(Page.position)
            )
        ).scalars().all()
        row_specs = []
        for r in rows:
            row_specs.append({"title": r.title, "icon": r.icon, "properties": copy.deepcopy(r.properties), "ydoc": await latest_state(session, r.id)})
        page = await new_database(
            session, user, parent_id=parent_id, title=title, icon=icon, private=private,
            schema=copy.deepcopy(source.db_schema), views=[{"name": v.name, "type": v.type, "config": copy.deepcopy(v.config)} for v in views],
            rows=row_specs, ydoc=state,
        )
        return page
    return await new_page(session, user, parent_id=parent_id, title=title, icon=icon, ydoc=state, private=private)
