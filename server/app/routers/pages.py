import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit, events, links, pagesvc, semantic
from .. import collab_client
from ..content import doc_to_json, html_to_json, json_to_html, json_to_markdown, markdown_to_json, text_to_json
from ..ydoc_utils import doc_from_state
from ..db import get_session
from ..models import Chunk, File, Favorite, Group, Notification, Page, PageContent, PagePermission, User
from ..permissions import LEVELS, Resolver, at_least, default_level, require, source_page, subject_for
from ..schemas import (
    PageCreate,
    PageDetail,
    PageMove,
    PageOut,
    PageUpdate,
    PermissionEntry,
    ContentIn,
    ContentOut,
    SearchHit,
    SharingIn,
    SharingOut,
)
from ..security import current_user

router = APIRouter(prefix="/api", tags=["pages"])


async def _resolver(session: AsyncSession, user: User) -> Resolver:
    return await Resolver.load(session, await subject_for(session, user))


@router.get("/pages", response_model=list[PageOut])
async def list_pages(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """返回当前用户可见的全部未删除页面（扁平列表，不含数据库记录），前端据 parent_id 组装成页面树。

    如果某页面可见而其上级不可见（单独分享给你的页面），前端把它当作顶层页面显示在「与我共享」中。
    """
    r = await _resolver(session, user)
    rows = await session.execute(
        select(Page).where(Page.deleted_at.is_(None), Page.kind != "row").order_by(Page.position)
    )
    return [pagesvc.page_out(p, r) for p in rows.scalars() if at_least(r.level(p.id), "view")]


@router.post("/pages", response_model=PageOut, status_code=201)
async def create_page(body: PageCreate, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    if body.parent_id is not None:
        parent = await pagesvc.live_page(session, body.parent_id)
        if parent.kind != "doc":
            raise HTTPException(400, "只能在普通页面下新建子页面；数据库记录请通过数据库接口新建")
        await require(session, user, body.parent_id, "edit")

    async def check_view(pid: uuid.UUID) -> None:
        await require(session, user, pid, "view")

    common = dict(parent_id=body.parent_id, title=body.title, icon=body.icon, private=body.private)
    if body.template:
        page = await pagesvc.from_template(session, user, body.template, check_view=check_view, **common)
    elif body.kind == "database":
        page = await pagesvc.new_database(session, user, **common)
    else:
        nodes = body.content if body.content is not None else (markdown_to_json(body.markdown) if body.markdown else None)
        if nodes:
            await links.resolve_wikilinks(session, await _resolver(session, user), nodes)
        page = await pagesvc.new_page(session, user, nodes=nodes, **common)
    await session.flush()
    await session.refresh(page)
    await events.emit(session, "page.created", page_id=page.id, data=events.page_payload(page), actor=user)
    await session.commit()
    await session.refresh(page)
    r = await _resolver(session, user)
    return pagesvc.page_out(page, r)


@router.get("/pages/{page_id}", response_model=PageDetail)
async def get_page(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    page = await pagesvc.live_page(session, page_id)
    r = await _resolver(session, user)
    level = r.level(page_id)
    if not at_least(level, "view"):
        raise HTTPException(404, "页面不存在或无权访问")
    ids = await pagesvc.ancestor_ids(session, page_id)
    crumbs: list[Page] = []
    if ids:
        found = {p.id: p for p in (await session.execute(select(Page).where(Page.id.in_(ids)))).scalars()}
        # 只显示有权查看的上级
        crumbs = [found[i] for i in ids if i in found and at_least(r.level(i), "view")]
    fav = await session.get(Favorite, (user.id, page_id))
    detail = PageDetail.model_validate(page)
    detail.my_level = level
    detail.is_private = r.is_private(page_id)
    detail.breadcrumbs = [pagesvc.page_out(c, r) for c in crumbs]
    detail.is_favorite = fav is not None
    detail.properties = page.properties or {}
    if page.kind == "database":
        detail.db_schema = page.db_schema
    elif page.kind == "row" and page.parent_id is not None:
        parent = await session.get(Page, page.parent_id)
        detail.db_schema = parent.db_schema if parent else None
    return detail


@router.patch("/pages/{page_id}", response_model=PageOut)
async def update_page(
    page_id: uuid.UUID, body: PageUpdate, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    page = await pagesvc.live_page(session, page_id)
    level = await require(session, user, page_id, "edit")
    fields = body.model_dump(exclude_unset=True)
    for key, value in fields.items():
        setattr(page, key, value)
    page.updated_by = user.id
    page.updated_at = datetime.now(UTC)
    if page.kind != "row":
        await events.emit(session, "page.updated", page_id=page.id, data={**events.page_payload(page), "changed": sorted(fields)}, actor=user)
    await session.commit()
    return pagesvc.page_out(page, level=level)


@router.post("/pages/{page_id}/move", response_model=PageOut)
async def move_page(
    page_id: uuid.UUID, body: PageMove, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    page = await pagesvc.live_page(session, page_id)
    if page.kind == "row":
        raise HTTPException(400, "数据库记录不能移动到页面树中")
    level = await require(session, user, page_id, "edit")
    if body.parent_id is not None:
        parent = await pagesvc.live_page(session, body.parent_id)
        if parent.kind != "doc":
            raise HTTPException(400, "只能移动到普通页面下")
        await require(session, user, body.parent_id, "edit")
        if body.parent_id in await pagesvc.descendant_ids(session, page_id):
            raise HTTPException(400, "不能把页面移动到它自己或它的子页面下")

    if body.before_id is not None:
        before = await pagesvc.live_page(session, body.before_id)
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
        position = await pagesvc.next_position(session, body.parent_id)

    page.parent_id = body.parent_id
    page.position = position
    page.updated_by = user.id
    page.updated_at = datetime.now(UTC)
    await session.commit()
    return pagesvc.page_out(page, level=level)


@router.delete("/pages/{page_id}", status_code=204)
async def trash_page(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """移入回收站：页面和全部子页面一起标记删除，可以整体恢复。"""
    page = await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "edit")
    await events.emit(session, "row.deleted" if page.kind == "row" else "page.deleted", page_id=page_id, data=events.page_payload(page), actor=user)
    ids = await pagesvc.descendant_ids(session, page_id)
    now = datetime.now(UTC)
    await session.execute(
        update(Page).where(Page.id.in_(ids), Page.deleted_at.is_(None)).values(deleted_at=now, updated_by=user.id)
    )
    await session.execute(update(Page).where(Page.id == page_id).values(trash_root=True))
    await session.commit()


@router.get("/trash", response_model=list[PageOut])
async def list_trash(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    r = await _resolver(session, user)
    rows = await session.execute(
        select(Page).where(Page.deleted_at.is_not(None), Page.trash_root.is_(True)).order_by(Page.deleted_at.desc())
    )
    return [pagesvc.page_out(p, r) for p in rows.scalars() if at_least(r.level(p.id), "edit")]


async def _trashed_root(session: AsyncSession, page_id: uuid.UUID) -> Page:
    page = await session.get(Page, page_id)
    if page is None or page.deleted_at is None or not page.trash_root:
        raise HTTPException(404, "回收站中没有这个页面")
    return page


@router.post("/pages/{page_id}/restore", response_model=PageOut)
async def restore_page(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    page = await _trashed_root(session, page_id)
    level = await require(session, user, page_id, "edit")
    if page.parent_id is not None:
        parent = await session.get(Page, page.parent_id)
        if parent is None or parent.deleted_at is not None:
            if page.kind == "row":
                raise HTTPException(400, "所属数据库已被删除，请先恢复数据库")
            page.parent_id = None  # 原父页面已不在，恢复到顶层
            page.position = await pagesvc.next_position(session, None)
    deleted_at = page.deleted_at
    ids = await pagesvc.descendant_ids(session, page_id)
    # 只恢复同一次删除操作中被一起删除的子页面
    await session.execute(
        update(Page).where(Page.id.in_(ids), Page.deleted_at == deleted_at).values(deleted_at=None, trash_root=False)
    )
    await session.commit()
    await session.refresh(page)
    return pagesvc.page_out(page, level=level)


@router.delete("/pages/{page_id}/permanent", status_code=204)
async def delete_permanently(
    page_id: uuid.UUID, request: Request, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    page = await _trashed_root(session, page_id)
    level = await require(session, user, page_id, "edit")
    if level != "full" and page.created_by != user.id:
        raise HTTPException(403, "只有创建者或拥有「完全控制」权限的人可以彻底删除")
    await session.execute(delete(Page).where(Page.id == page_id))  # 子页面通过外键级联删除
    audit.record(session, "page.delete_permanently", user=user, request=request, target_type="page", target_id=page_id, target_title=page.title)
    await session.commit()


# ------------------------------------------------------------------ 收藏


@router.get("/favorites", response_model=list[PageOut])
async def list_favorites(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    r = await _resolver(session, user)
    rows = await session.execute(
        select(Page)
        .join(Favorite, Favorite.page_id == Page.id)
        .where(Favorite.user_id == user.id, Page.deleted_at.is_(None))
        .order_by(Favorite.created_at)
    )
    return [pagesvc.page_out(p, r) for p in rows.scalars() if at_least(r.level(p.id), "view")]


@router.put("/pages/{page_id}/favorite", status_code=204)
async def add_favorite(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "view")
    if await session.get(Favorite, (user.id, page_id)) is None:
        session.add(Favorite(user_id=user.id, page_id=page_id))
        await session.commit()


@router.delete("/pages/{page_id}/favorite", status_code=204)
async def remove_favorite(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await session.execute(delete(Favorite).where(Favorite.user_id == user.id, Favorite.page_id == page_id))
    await session.commit()


# ------------------------------------------------------------------ 共享与权限


async def _named_entries(session: AsyncSession, entries: list[PagePermission]) -> list[PermissionEntry]:
    user_ids = [e.subject_id for e in entries if e.subject_type == "user"]
    group_ids = [e.subject_id for e in entries if e.subject_type == "group"]
    users = {u.id: u.name for u in (await session.execute(select(User).where(User.id.in_(user_ids)))).scalars()} if user_ids else {}
    groups = {g.id: g.name for g in (await session.execute(select(Group).where(Group.id.in_(group_ids)))).scalars()} if group_ids else {}
    out = []
    for e in sorted(entries, key=lambda e: (e.subject_type != "everyone", e.subject_type, -LEVELS[e.level])):
        if e.subject_type == "everyone":
            name = "全体成员"
        else:
            name = (users if e.subject_type == "user" else groups).get(e.subject_id, "（已删除）")
        out.append(PermissionEntry(subject_type=e.subject_type, subject_id=e.subject_id, level=e.level, name=name))
    return out


async def _entries_of(session: AsyncSession, page_id: uuid.UUID) -> list[PagePermission]:
    return list((await session.execute(select(PagePermission).where(PagePermission.page_id == page_id))).scalars())


@router.get("/pages/{page_id}/sharing", response_model=SharingOut)
async def get_sharing(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    page = await pagesvc.live_page(session, page_id)
    level = await require(session, user, page_id, "view")
    if page.share_mode == "custom":
        entries = await _named_entries(session, await _entries_of(session, page_id))
        return SharingOut(mode="custom", entries=entries, default_level=default_level(), my_level=level)
    src = await source_page(session, page_id)
    if src is None:
        entries = [PermissionEntry(subject_type="everyone", level=default_level(), name="全体成员")]
        return SharingOut(mode="inherit", entries=entries, default_level=default_level(), my_level=level)
    src_page = await session.get(Page, src)
    entries = await _named_entries(session, await _entries_of(session, src))
    return SharingOut(
        mode="inherit", entries=entries, inherited_from=pagesvc.page_out(src_page), default_level=default_level(), my_level=level
    )


@router.put("/pages/{page_id}/sharing", response_model=SharingOut)
async def set_sharing(
    page_id: uuid.UUID,
    body: SharingIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    page = await pagesvc.live_page(session, page_id)
    if page.kind == "row":
        raise HTTPException(400, "数据库记录沿用所属数据库的权限")
    await require(session, user, page_id, "full")
    old = await _entries_of(session, page_id)
    old_users = {e.subject_id for e in old if e.subject_type == "user"}
    await session.execute(delete(PagePermission).where(PagePermission.page_id == page_id))
    page.share_mode = body.mode
    added: dict[tuple, PermissionEntry] = {}
    if body.mode == "custom":
        for e in body.entries:
            sid = None if e.subject_type == "everyone" else e.subject_id
            if e.subject_type != "everyone" and sid is None:
                raise HTTPException(400, "缺少授权对象")
            key = (e.subject_type, sid)
            if key not in added or LEVELS[e.level] > LEVELS[added[key].level]:
                added[key] = e
        if user.role != "admin":
            # 防止把自己锁在外面：设置者始终保留「完全控制」
            added[("user", user.id)] = PermissionEntry(subject_type="user", subject_id=user.id, level="full")
        for (stype, sid), e in added.items():
            if stype == "user" and await session.get(User, sid) is None:
                raise HTTPException(400, "授权的成员不存在")
            if stype == "group" and await session.get(Group, sid) is None:
                raise HTTPException(400, "授权的团队不存在")
            session.add(PagePermission(page_id=page_id, subject_type=stype, subject_id=sid, level=e.level))
            if stype == "user" and sid != user.id and sid not in old_users:
                session.add(Notification(user_id=sid, type="share", page_id=page_id, actor_id=user.id, body=e.level))
    audit.record(session, "page.share", user=user, request=request, target_type="page", target_id=page_id, target_title=page.title,
                 detail={"mode": body.mode, "entries": [{"type": t, "id": str(i) if i else None, "level": e.level} for (t, i), e in added.items()]})
    await session.commit()
    return await get_sharing(page_id, user, session)


# ------------------------------------------------------------------ 搜索


def _snippet(content: str, q: str, width: int = 60) -> str:
    idx = content.lower().find(q.lower())
    if idx < 0:
        return content[: width * 2]
    start = max(0, idx - width)
    return ("…" if start else "") + content[start : idx + len(q) + width].replace("\n", " ")


@router.get("/search", response_model=list[SearchHit])
async def search(
    q: str = Query(min_length=1, max_length=200),
    mode: str = Query("hybrid", pattern="^(hybrid|keyword)$"),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    """全文搜索。开启向量模型（EMBEDDING_ENABLED）后同时做语义检索，两路结果融合排序。"""
    r = await _resolver(session, user)
    tag = q.strip()
    if tag.startswith("#") and len(tag) > 1 and " " not in tag:
        # 「#标签」：列出带该标签（含子标签）的页面
        return [SearchHit(id=p.id, title=p.title, icon=p.icon, snippet=snip, updated_at=p.updated_at, match="tag")
                for p, snip in await links.pages_with_tag(session, r, tag, limit=40)]
    hits = await _keyword_search(session, r, q)
    if mode == "keyword" or not semantic.enabled() or len(q.strip()) < 2:
        return hits
    return await _hybrid(session, r, q, hits)


async def _hybrid(session: AsyncSession, r: Resolver, q: str, keyword_hits: list[SearchHit]) -> list[SearchHit]:
    try:
        [vec] = await semantic.embed([q])
    except semantic.EmbeddingError:
        return keyword_hits
    dist = Chunk.embedding.cosine_distance(vec)
    rows = (await session.execute(
        select(Chunk.page_id, Chunk.file_id, Chunk.text, dist.label("d"))
        .join(Page, Page.id == Chunk.page_id)
        .where(Page.deleted_at.is_(None), Chunk.embedding.is_not(None))
        .order_by(dist)
        .limit(200)
    )).all()
    best: dict[tuple, tuple] = {}
    for page_id, file_id, body, d in rows:
        if not at_least(r.level(page_id), "view"):
            continue
        key = (page_id, file_id)
        if key not in best:
            best[key] = (float(d), body)
    # 只保留相关度足够的语义结果
    ranked = [(k, v) for k, v in sorted(best.items(), key=lambda kv: kv[1][0]) if v[0] <= 0.75][:30]
    score: dict[tuple, float] = {}
    out: dict[tuple, SearchHit] = {}
    for i, h in enumerate(keyword_hits, 1):
        key = (h.id, h.file_id)
        score[key] = score.get(key, 0) + 1 / (semantic.RRF_K + i)
        out[key] = h
        h.match = "keyword"
    if ranked:
        pages = {p.id: p for p in (await session.execute(select(Page).where(Page.id.in_({k[0] for k, _ in ranked})))).scalars()}
        files = {}
        fids = {k[1] for k, _ in ranked if k[1]}
        if fids:
            files = {f.id: f for f in (await session.execute(select(File).where(File.id.in_(fids)))).scalars()}
        for i, (key, (d, body)) in enumerate(ranked, 1):
            score[key] = score.get(key, 0) + 1 / (semantic.RRF_K + i)
            if key in out:
                out[key].match = "both"
                continue
            p = pages.get(key[0])
            if p is None:
                continue
            f = files.get(key[1]) if key[1] else None
            out[key] = SearchHit(id=p.id, title=p.title, icon=p.icon, snippet=body[:160].replace("\n", " "), updated_at=p.updated_at,
                                 file_id=f.id if f else None, file_name=f.name if f else None, match="semantic")
    return [out[k] for k in sorted(out, key=lambda k: -score[k])][:40]


async def _keyword_search(session: AsyncSession, r: Resolver, q: str) -> list[SearchHit]:
    pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = await session.execute(
        select(Page, PageContent.text)
        .join(PageContent, PageContent.page_id == Page.id, isouter=True)
        .where(Page.deleted_at.is_(None), or_(Page.title.ilike(pattern), PageContent.text.ilike(pattern)))
        .order_by(Page.updated_at.desc())
        .limit(200)
    )
    hits = []
    for p, body in rows.all():
        if not at_least(r.level(p.id), "view"):
            continue
        hits.append(SearchHit(id=p.id, title=p.title, icon=p.icon, snippet=_snippet(body or "", q), updated_at=p.updated_at))
        if len(hits) >= 30:
            break
    # 附件中的文字（PDF、Office、图片 OCR、音视频转写）
    files = await session.execute(
        select(File, Page)
        .join(Page, Page.id == File.page_id)
        .where(Page.deleted_at.is_(None), or_(File.name.ilike(pattern), File.extracted_text.ilike(pattern)))
        .order_by(File.created_at.desc())
        .limit(100)
    )
    file_hits = 0
    for f, p in files.all():
        if file_hits >= 20 or not at_least(r.level(p.id), "view"):
            continue
        hits.append(SearchHit(
            id=p.id, title=p.title, icon=p.icon, updated_at=f.created_at,
            snippet=_snippet(f.extracted_text or "", q) if (f.extracted_text and q.lower() in f.extracted_text.lower()) else "",
            file_id=f.id, file_name=f.name,
        ))
        file_hits += 1
    return hits


# ------------------------------------------------------------------ 正文读写（开放接口）


@router.get("/pages/{page_id}/content", response_model=ContentOut)
async def get_content(
    page_id: uuid.UUID,
    format: str = Query("markdown", pattern="^(markdown|html|text|json)$"),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    """读取页面正文，可选 markdown / html / text / json（ProseMirror 结构）。"""
    page = await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "view")
    state = await pagesvc.latest_state(session, page_id)
    nodes = doc_to_json(doc_from_state(state))
    out = ContentOut(id=page.id, title=page.title, format=format)
    if format == "markdown":
        out.content = json_to_markdown(nodes)
    elif format == "html":
        out.content = json_to_html(nodes)
    elif format == "text":
        content = await session.get(PageContent, page_id)
        out.content = content.text if content else ""
    else:
        out.nodes = nodes
    return out


@router.post("/pages/{page_id}/content", response_model=ContentOut)
async def write_content(
    page_id: uuid.UUID, body: ContentIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    """写入页面正文：mode=append 追加到末尾，mode=replace 替换全部内容。正在编辑的人会实时看到变化。"""
    page = await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "edit")
    if body.nodes is not None:
        nodes = body.nodes
    elif body.format == "html":
        nodes = html_to_json(body.content or "")
    elif body.format == "text":
        nodes = text_to_json(body.content or "")
    else:
        nodes = markdown_to_json(body.content or "")
    await links.resolve_wikilinks(session, await _resolver(session, user), nodes)
    await collab_client.write_content(session, page_id, nodes, replace=body.mode == "replace")
    page = await session.get(Page, page_id)
    page.updated_at = datetime.now(UTC)
    page.updated_by = user.id
    if page.kind != "row":
        await events.emit(session, "page.updated", page_id=page.id, data={**events.page_payload(page), "changed": ["content"]}, actor=user)
    await semantic.schedule_page(session, page_id, delay=0)
    await session.commit()
    return await get_content(page_id, "markdown", user, session)
