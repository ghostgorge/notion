"""知识网络接口（第五阶段）：反向链接、关系图谱、标签、页面链接候选、每日笔记、Markdown 库导入导出。"""

import re
import uuid
import datetime as dt
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit, links, pagesvc, vault
from ..config import get_settings
from ..content import markdown_to_json
from ..db import get_session
from ..models import Page, User
from ..permissions import Resolver, at_least, require, subject_for
from ..schemas import PageOut
from ..security import current_user

router = APIRouter(prefix="/api", tags=["knowledge"])


class RefOut(BaseModel):
    id: uuid.UUID
    title: str
    icon: str | None
    kind: str
    snippet: str
    updated_at: datetime


def _ref(p: Page, snippet: str) -> RefOut:
    return RefOut(id=p.id, title=p.title, icon=p.icon, kind=p.kind, snippet=snippet, updated_at=p.updated_at)


async def _resolver(session: AsyncSession, user: User) -> Resolver:
    return await Resolver.load(session, await subject_for(session, user))


@router.get("/pages/{page_id}/backlinks")
async def page_backlinks(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """引用了本页的页面（反向链接），以及提到本页标题但尚未链接的页面。"""
    page = await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "view")
    linked, mentions = await links.backlinks(session, await _resolver(session, user), page)
    return {"links": [_ref(r.page, r.snippet) for r in linked], "mentions": [_ref(r.page, r.snippet) for r in mentions]}


@router.get("/graph")
async def page_graph(
    page_id: uuid.UUID | None = None,
    depth: int = Query(1, ge=1, le=3),
    tags: bool = False,
    orphans: bool = True,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    """关系图谱：不带 page_id 为全局图谱；带 page_id 为该页面周围 depth 层的局部图谱。"""
    if page_id is not None:
        await pagesvc.live_page(session, page_id)
        await require(session, user, page_id, "view")
    return await links.graph(session, await _resolver(session, user), center=page_id, depth=depth, with_tags=tags, orphans=orphans)


@router.get("/tags")
async def list_tags(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return await links.tag_counts(session, await _resolver(session, user))


@router.get("/tags/{name:path}", response_model=list[RefOut])
async def tag_pages(name: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await links.pages_with_tag(session, await _resolver(session, user), name)
    return [_ref(p, s) for p, s in rows]


@router.get("/links/suggest", response_model=list[RefOut])
async def suggest(q: str = "", user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """「[[」输入时的页面候选：按标题匹配，标题以关键词开头的排在前面；没有关键词时给出最近编辑的页面。"""
    r = await _resolver(session, user)
    q = q.strip()
    stmt = select(Page).where(Page.deleted_at.is_(None), Page.is_template.is_(False))
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(Page.title.ilike(pattern)).order_by(
            (~Page.title.ilike(q.replace("%", "\\%").replace("_", "\\_") + "%")).asc(), func.length(Page.title), Page.updated_at.desc())
    else:
        stmt = stmt.where(Page.kind != "row").order_by(Page.updated_at.desc())
    out = []
    for p in (await session.execute(stmt.limit(200))).scalars():
        if at_least(r.level(p.id), "view"):
            out.append(_ref(p, ""))
            if len(out) >= 10:
                break
    return out


class ResolveIn(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=500)


@router.post("/links/resolve")
async def resolve(body: ResolveIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """页面链接显示用：返回当前用户可见页面的最新标题与图标；无权或已删除的不返回。"""
    if not body.ids:
        return {}
    r = await _resolver(session, user)
    rows = (await session.execute(select(Page).where(Page.id.in_(body.ids), Page.deleted_at.is_(None)))).scalars()
    return {str(p.id): {"title": p.title, "icon": p.icon, "kind": p.kind} for p in rows if at_least(r.level(p.id), "view")}


class MarkdownIn(BaseModel):
    markdown: str = Field(max_length=2_000_000)


@router.post("/markdown/convert")
async def convert_markdown(body: MarkdownIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """编辑器粘贴 Markdown 时调用：与导入使用同一套解析规则（含 [[链接]]、#标签、公式），返回编辑器节点。"""
    nodes = markdown_to_json(body.markdown)
    await links.resolve_wikilinks(session, await _resolver(session, user), nodes)
    return {"nodes": nodes}


# ---------------------------------------------------------------- 每日笔记

DAILY_FOLDER = "每日笔记"
DAILY_TEMPLATE = "## 今日计划\n\n- [ ] \n\n## 记录\n\n"


class DailyIn(BaseModel):
    date: dt.date | None = None


@router.post("/daily", response_model=PageOut)
async def daily_note(body: DailyIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """打开（不存在则创建）某天的笔记，放在「私人 / 每日笔记」下。"""
    day = (body.date or dt.date.today()).isoformat()
    r = await _resolver(session, user)
    folders = (await session.execute(
        select(Page).where(Page.parent_id.is_(None), Page.title == DAILY_FOLDER, Page.created_by == user.id,
                           Page.deleted_at.is_(None), Page.kind == "doc").order_by(Page.created_at)
    )).scalars().all()
    folder = next((f for f in folders if r.is_private(f.id)), None)
    if folder is None:
        folder = await pagesvc.new_page(session, user, parent_id=None, title=DAILY_FOLDER, icon="📅", private=True)
    note = (await session.execute(
        select(Page).where(Page.parent_id == folder.id, Page.title == day, Page.deleted_at.is_(None))
    )).scalars().first()
    if note is None:
        note = await pagesvc.new_page(session, user, parent_id=folder.id, title=day, icon="🗓️",
                                      nodes=markdown_to_json(DAILY_TEMPLATE))
    await session.commit()
    await session.refresh(note)
    return pagesvc.page_out(note, await _resolver(session, user))


# ---------------------------------------------------------------- Markdown 库（Obsidian 兼容）导入导出


@router.get("/pages/{page_id}/export/vault")
async def export_vault(page_id: uuid.UUID, request: Request, user: User = Depends(current_user),
                       session: AsyncSession = Depends(get_session)):
    """把页面及其子页面导出为 Markdown 文件夹（zip）：[[双向链接]]、#标签、附件和属性都会保留，可直接用常见笔记软件打开。"""
    page = await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "view")
    r = await _resolver(session, user)
    spool, count = await vault.export_vault(session, r, page)
    audit.record(session, "page.export", user=user, request=request, target_type="page", target_id=page_id,
                 target_title=page.title, detail={"format": "vault", "pages": count})
    await session.commit()
    name = vault.safe_name(page.title) or "位面导出"
    from urllib.parse import quote

    def stream():
        try:
            while chunk := spool.read(1024 * 256):
                yield chunk
        finally:
            spool.close()

    return StreamingResponse(stream(), media_type="application/zip",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.zip"})


@router.post("/import/vault", response_model=PageOut, status_code=201)
async def import_vault(
    file: UploadFile = File(...),
    parent_id: uuid.UUID | None = Form(default=None),
    private: bool = Form(default=False),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    """导入 Markdown 文件夹（zip，例如笔记软件的整个库）：目录变为页面层级，[[链接]]、#标签、图片与附件一并导入。"""
    limit = get_settings().max_upload_mb * 1024 * 1024
    if (file.size or 0) > limit:
        raise HTTPException(413, f"文件不能超过 {get_settings().max_upload_mb} MB")
    if parent_id is not None:
        parent = await pagesvc.live_page(session, parent_id)
        if parent.kind != "doc":
            raise HTTPException(400, "只能导入到普通页面下")
        await require(session, user, parent_id, "edit")
    title = re.sub(r"\.zip$", "", (file.filename or "导入的笔记").strip(), flags=re.I)[:500] or "导入的笔记"
    root = await vault.import_vault(session, user, file.file, title=title, parent_id=parent_id, private=private)
    await session.commit()
    await session.refresh(root)
    return pagesvc.page_out(root, await _resolver(session, user))
