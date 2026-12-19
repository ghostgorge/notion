"""数据库（多视图表格）接口。

数据库本身是 kind=database 的页面，字段定义存在 db_schema；每条记录是 kind=row 的子页面，
字段值存在 properties，记录也有自己的正文，可以像普通页面一样打开编辑。
"""

import csv
import io
import uuid
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit, events, pagesvc
from ..db import get_session
from ..dbschema import clean_values, text_value, validate_schema
from ..models import DatabaseView, Page, User
from ..permissions import Resolver, at_least, require, subject_for
from ..schemas import DatabaseOut, RowIn, RowOut, SchemaIn, ViewIn, ViewOut
from ..security import current_user

router = APIRouter(prefix="/api", tags=["databases"])

MAX_ROWS = 5000


async def _database(session: AsyncSession, db_id: uuid.UUID) -> Page:
    page = await pagesvc.live_page(session, db_id)
    if page.kind != "database":
        raise HTTPException(404, "数据库不存在")
    return page


async def _rows(session: AsyncSession, db_id: uuid.UUID, limit: int = MAX_ROWS) -> list[Page]:
    rows = await session.execute(
        select(Page)
        .where(Page.parent_id == db_id, Page.kind == "row", Page.deleted_at.is_(None))
        .order_by(Page.position, Page.created_at)
        .limit(limit)
    )
    return list(rows.scalars())


def _row_out(p: Page) -> RowOut:
    return RowOut(
        id=p.id, title=p.title, icon=p.icon, properties=p.properties or {}, position=p.position,
        created_at=p.created_at, updated_at=p.updated_at, created_by=p.created_by, updated_by=p.updated_by,
    )


async def _version(session: AsyncSession, db: Page) -> str:
    """数据库的版本号：字段、视图或任意记录变化时都会改变，前端据此轮询刷新。"""
    latest, count = (
        await session.execute(
            select(func.max(Page.updated_at), func.count()).where(Page.parent_id == db.id, Page.kind == "row", Page.deleted_at.is_(None))
        )
    ).one()
    stamps = [db.updated_at.timestamp()] + ([latest.timestamp()] if latest else [])
    return f"{max(stamps):.6f}-{count}"


def _touch(db: Page, user: User) -> None:
    db.updated_at = datetime.now(UTC)
    db.updated_by = user.id


@router.get("/databases/{db_id}", response_model=DatabaseOut, response_model_by_alias=True)
async def get_database(db_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    db = await _database(session, db_id)
    resolver = await Resolver.load(session, await subject_for(session, user))
    level = resolver.level(db_id)
    if not at_least(level, "view"):
        raise HTTPException(404, "页面不存在或无权访问")
    views = (await session.execute(select(DatabaseView).where(DatabaseView.database_id == db_id).order_by(DatabaseView.position))).scalars()
    rows = await _rows(session, db_id)

    related = {}
    for prop in (db.db_schema or {}).get("properties", []):
        if prop["type"] != "relation" or not prop.get("database_id"):
            continue
        try:
            target_id = uuid.UUID(str(prop["database_id"]))
        except ValueError:
            continue
        target = await session.get(Page, target_id)
        if target is None or target.deleted_at is not None or target.kind != "database" or not at_least(resolver.level(target_id), "view"):
            related[prop["id"]] = {"database_id": str(target_id), "title": "", "schema": None, "rows": [], "missing": True}
            continue
        target_rows = rows if target_id == db_id else await _rows(session, target_id)
        related[prop["id"]] = {
            "database_id": str(target_id),
            "title": target.title,
            "schema": target.db_schema,
            "rows": [{"id": str(r.id), "title": r.title, "icon": r.icon, "properties": r.properties or {}} for r in target_rows],
        }
    return DatabaseOut(
        page=pagesvc.page_out(db, resolver),
        schema=db.db_schema or {"properties": []},
        views=[ViewOut.model_validate(v) for v in views],
        rows=[_row_out(r) for r in rows],
        related=related,
        version=await _version(session, db),
        my_level=level,
    )


@router.get("/databases/{db_id}/version")
async def get_version(db_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    db = await _database(session, db_id)
    await require(session, user, db_id, "view")
    return {"version": await _version(session, db)}


@router.put("/databases/{db_id}/schema")
async def put_schema(
    db_id: uuid.UUID, body: SchemaIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    db = await _database(session, db_id)
    await require(session, user, db_id, "edit")
    schema = validate_schema({**(db.db_schema or {}), "properties": body.properties})
    for p in schema["properties"]:
        if p["type"] == "relation":
            try:
                target = await session.get(Page, uuid.UUID(str(p.get("database_id"))))
            except ValueError:
                target = None
            if target is None or target.kind != "database":
                raise HTTPException(400, f"字段「{p['name']}」关联的数据库不存在")
            await require(session, user, target.id, "view")
        if p["type"] == "rollup":
            rel = next((x for x in schema["properties"] if x["id"] == p.get("relation") and x["type"] == "relation"), None)
            if rel is None:
                raise HTTPException(400, f"汇总字段「{p['name']}」需要选择一个关联字段")
    db.db_schema = schema
    _touch(db, user)
    await session.commit()
    return {"schema": schema, "version": await _version(session, db)}


# ------------------------------------------------------------------ 视图


@router.post("/databases/{db_id}/views", response_model=ViewOut, status_code=201)
async def create_view(db_id: uuid.UUID, body: ViewIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    db = await _database(session, db_id)
    await require(session, user, db_id, "edit")
    pos = await session.scalar(select(func.max(DatabaseView.position)).where(DatabaseView.database_id == db_id))
    view = DatabaseView(
        database_id=db_id, name=body.name or "新视图", type=body.type or "table", config=body.config or {}, position=(pos or 0) + 1
    )
    session.add(view)
    _touch(db, user)
    await session.commit()
    await session.refresh(view)
    return view


async def _view(session: AsyncSession, user: User, view_id: uuid.UUID) -> tuple[DatabaseView, Page]:
    view = await session.get(DatabaseView, view_id)
    if view is None:
        raise HTTPException(404, "视图不存在")
    db = await _database(session, view.database_id)
    await require(session, user, db.id, "edit")
    return view, db


@router.patch("/views/{view_id}", response_model=ViewOut)
async def update_view(view_id: uuid.UUID, body: ViewIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    view, db = await _view(session, user, view_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(view, key, value)
    _touch(db, user)
    await session.commit()
    await session.refresh(view)
    return view


@router.delete("/views/{view_id}", status_code=204)
async def delete_view(view_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    view, db = await _view(session, user, view_id)
    count = await session.scalar(select(func.count()).select_from(DatabaseView).where(DatabaseView.database_id == db.id))
    if count <= 1:
        raise HTTPException(400, "至少保留一个视图")
    await session.delete(view)
    _touch(db, user)
    await session.commit()


# ------------------------------------------------------------------ 记录


async def _position_before(session: AsyncSession, db_id: uuid.UUID, before_id: uuid.UUID, exclude: uuid.UUID | None) -> float:
    before = await session.get(Page, before_id)
    if before is None or before.parent_id != db_id or before.kind != "row":
        raise HTTPException(400, "before_id 不是这个数据库中的记录")
    cond = [Page.parent_id == db_id, Page.kind == "row", Page.deleted_at.is_(None), Page.position < before.position]
    if exclude is not None:
        cond.append(Page.id != exclude)
    prev = await session.scalar(select(func.max(Page.position)).where(*cond))
    prev = prev if prev is not None else before.position - 1
    return (prev + before.position) / 2


@router.post("/databases/{db_id}/rows", response_model=RowOut, status_code=201)
async def create_row(db_id: uuid.UUID, body: RowIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    db = await _database(session, db_id)
    await require(session, user, db_id, "edit")
    count = await session.scalar(
        select(func.count()).where(Page.parent_id == db_id, Page.kind == "row", Page.deleted_at.is_(None))
    )
    if count >= MAX_ROWS:
        raise HTTPException(400, f"单个数据库最多 {MAX_ROWS} 条记录")
    position = await _position_before(session, db_id, body.before_id, None) if body.before_id else None
    row = await pagesvc.new_page(
        session, user, parent_id=db_id, kind="row", title=body.title or "", icon=body.icon,
        properties=clean_values(db.db_schema, body.properties), position=position,
    )
    _touch(db, user)
    await session.flush()
    await session.refresh(row)
    await events.row_event(session, "created", row, actor=user)
    await session.commit()
    await session.refresh(row)
    return _row_out(row)


async def _row(session: AsyncSession, row_id: uuid.UUID) -> tuple[Page, Page]:
    row = await pagesvc.live_page(session, row_id)
    if row.kind != "row" or row.parent_id is None:
        raise HTTPException(404, "记录不存在")
    return row, await _database(session, row.parent_id)


@router.patch("/rows/{row_id}", response_model=RowOut)
async def update_row(row_id: uuid.UUID, body: RowIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    row, db = await _row(session, row_id)
    await require(session, user, db.id, "edit")
    fields = body.model_dump(exclude_unset=True)
    before = {"title": row.title, **(row.properties or {})}
    changed: list[str] = []
    if "title" in fields and body.title is not None:
        if body.title != row.title:
            changed.append("title")
        row.title = body.title
    if "icon" in fields:
        row.icon = body.icon
    if body.properties:
        cleaned = clean_values(db.db_schema, body.properties)
        changed += [k for k, v in cleaned.items() if (row.properties or {}).get(k) != v]
        row.properties = {**(row.properties or {}), **cleaned}
    if body.before_id:
        row.position = await _position_before(session, db.id, body.before_id, row.id)
    elif body.to_end:
        row.position = await pagesvc.next_position(session, db.id)
    row.updated_at = datetime.now(UTC)
    row.updated_by = user.id
    if changed:
        await events.row_event(session, "updated", row, actor=user, changed=changed,
                               before={k: before.get(k) for k in changed})
    await session.commit()
    await session.refresh(row)
    return _row_out(row)


@router.delete("/rows/{row_id}", status_code=204)
async def delete_row(row_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    row, db = await _row(session, row_id)
    await require(session, user, db.id, "edit")
    await events.row_event(session, "deleted", row, actor=user)
    now = datetime.now(UTC)
    ids = await pagesvc.descendant_ids(session, row.id)
    await session.execute(update(Page).where(Page.id.in_(ids), Page.deleted_at.is_(None)).values(deleted_at=now, updated_by=user.id))
    row.trash_root = True
    _touch(db, user)
    await session.commit()


@router.post("/rows/{row_id}/duplicate", response_model=RowOut, status_code=201)
async def duplicate_row(row_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    row, db = await _row(session, row_id)
    await require(session, user, db.id, "edit")
    state = await pagesvc.latest_state(session, row.id)
    copy_ = await pagesvc.new_page(
        session, user, parent_id=db.id, kind="row", title=row.title, icon=row.icon,
        properties=dict(row.properties or {}), ydoc=state, position=row.position + 0.0001,
    )
    _touch(db, user)
    await session.flush()
    await session.refresh(copy_)
    await events.row_event(session, "created", copy_, actor=user)
    await session.commit()
    await session.refresh(copy_)
    return _row_out(copy_)


# ------------------------------------------------------------------ 导出


def table_matrix(schema: dict, rows: list[Page], users: dict, related_titles: dict) -> tuple[list[str], list[list[str]]]:
    props = [p for p in schema.get("properties", []) if p["type"] not in ("formula", "rollup")]
    header = [p["name"] for p in props]
    data = []
    for r in rows:
        line = []
        for p in props:
            t = p["type"]
            if t == "title":
                line.append(r.title)
            elif t == "created_time":
                line.append(r.created_at.strftime("%Y-%m-%d %H:%M"))
            elif t == "updated_time":
                line.append(r.updated_at.strftime("%Y-%m-%d %H:%M"))
            elif t == "created_by":
                line.append(users.get(str(r.created_by), ""))
            elif t == "relation":
                ids = (r.properties or {}).get(p["id"]) or []
                line.append(", ".join(related_titles.get(i, "") for i in ids))
            else:
                line.append(text_value(schema, p["id"], (r.properties or {}).get(p["id"]), users))
        data.append(line)
    return header, data


@router.get("/databases/{db_id}/export")
async def export_database(
    db_id: uuid.UUID,
    request: Request,
    format: str = Query("csv", pattern="^(csv|xlsx)$"),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    db = await _database(session, db_id)
    await require(session, user, db_id, "view")
    audit.record(session, "database.export", user=user, request=request, target_type="page", target_id=db_id,
                 target_title=db.title, detail={"format": format})
    await session.commit()
    rows = await _rows(session, db_id)
    users = {str(u.id): u.name for u in (await session.execute(select(User))).scalars()}
    related_ids = set()
    for p in (db.db_schema or {}).get("properties", []):
        if p["type"] == "relation":
            for r in rows:
                related_ids.update((r.properties or {}).get(p["id"]) or [])
    related_titles = {}
    if related_ids:
        ids = []
        for i in related_ids:
            try:
                ids.append(uuid.UUID(i))
            except ValueError:
                pass
        related_titles = {str(p.id): p.title for p in (await session.execute(select(Page).where(Page.id.in_(ids)))).scalars()}
    header, data = table_matrix(db.db_schema or {}, rows, users, related_titles)
    name = db.title or "未命名数据库"
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(header)
        writer.writerows(data)
        body = ("\ufeff" + buf.getvalue()).encode()  # 带 BOM，Excel 打开不乱码
        mime = "text/csv; charset=utf-8"
    else:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = name[:31].translate(str.maketrans("", "", "[]:*?/\\")) or "Sheet1"
        ws.append(header)
        for line in data:
            ws.append(line)
        out = io.BytesIO()
        wb.save(out)
        body = out.getvalue()
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(
        body, media_type=mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.{format}"},
    )
