"""知识网络（第五阶段）：页面之间的双向链接、标签、关系图谱。

正文中的「[[页面]]」保存为 pageLink 节点（属性 id、title），「#标签」保存为 tag 节点。
每次正文写回数据库时（协同服务定期保存、导入、新建页面）同步到 page_links / page_tags 两张表，
供反向链接、关系图谱、标签检索使用。所有查询结果都按当前用户的页面权限过滤。
"""

import re
import uuid
from collections import deque
from dataclasses import dataclass

from pycrdt import Doc
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Page, PageContent, PageLink, PageTag
from .permissions import Resolver, at_least
from .ydoc_utils import extract_refs, normalize_tag

GRAPH_MAX_NODES = 2000


# ---------------------------------------------------------------- 同步


async def sync_doc(session: AsyncSession, page_id: uuid.UUID, doc: Doc) -> None:
    links, tags = extract_refs(doc)
    await replace(session, page_id, links, tags)


async def replace(session: AsyncSession, page_id: uuid.UUID, links: dict[str, int], tags: set[str]) -> None:
    """用正文中的引用替换数据库中的记录；没有变化时不写库。"""
    wanted: dict[uuid.UUID, int] = {}
    for raw, n in links.items():
        try:
            target = uuid.UUID(str(raw))
        except ValueError:
            continue
        if target != page_id:
            wanted[target] = wanted.get(target, 0) + n
    if wanted:  # 只保留确实存在的页面（外键）
        existing = set((await session.execute(select(Page.id).where(Page.id.in_(wanted)))).scalars())
        wanted = {k: v for k, v in wanted.items() if k in existing}

    current = {t: c for t, c in (await session.execute(
        select(PageLink.target_id, PageLink.count).where(PageLink.source_id == page_id))).all()}
    if current != wanted:
        await session.execute(delete(PageLink).where(PageLink.source_id == page_id))
        if wanted:
            await session.execute(insert(PageLink).values(
                [{"source_id": page_id, "target_id": t, "count": c} for t, c in wanted.items()]).on_conflict_do_nothing())

    tags = {t for t in (normalize_tag(x) for x in tags) if t}
    current_tags = set((await session.execute(select(PageTag.tag).where(PageTag.page_id == page_id))).scalars())
    if current_tags != tags:
        await session.execute(delete(PageTag).where(PageTag.page_id == page_id))
        if tags:
            await session.execute(insert(PageTag).values([{"page_id": page_id, "tag": t} for t in tags]).on_conflict_do_nothing())


# ---------------------------------------------------------------- [[标题]] 解析


async def resolve_wikilinks(session: AsyncSession, resolver: Resolver, nodes: list[dict]) -> None:
    """把只有标题、没有 id 的页面链接（来自 Markdown 的 [[标题]]）解析为当前用户可见的同名页面。

    找不到的保留为「未创建」的链接：点击时可以新建同名页面（与常见笔记软件的行为一致）。
    """
    pending: list[dict] = []

    def walk(items: list[dict]) -> None:
        for n in items:
            if n.get("type") == "pageLink" and not (n.get("attrs") or {}).get("id"):
                pending.append(n)
            if n.get("content"):
                walk(n["content"])

    walk(nodes)
    titles = {(n["attrs"].get("title") or "").strip().lower() for n in pending}
    titles.discard("")
    if not titles:
        return
    rows = await session.execute(
        select(Page.id, Page.title, Page.kind)
        .where(func.lower(Page.title).in_(titles), Page.deleted_at.is_(None))
        .order_by((Page.kind == "row").asc(), Page.updated_at.desc())
    )
    found: dict[str, uuid.UUID] = {}
    for pid, title, _kind in rows.all():
        key = (title or "").strip().lower()
        if key not in found and at_least(resolver.level(pid), "view"):
            found[key] = pid
    for n in pending:
        pid = found.get((n["attrs"].get("title") or "").strip().lower())
        if pid:
            n["attrs"]["id"] = str(pid)


# ---------------------------------------------------------------- 查询


@dataclass
class Ref:
    page: Page
    snippet: str


def snippet_around(text: str, needle: str, width: int = 70) -> str:
    text = text or ""
    i = text.lower().find(needle.lower()) if needle else -1
    if i < 0:
        return text[: width * 2].replace("\n", " ")
    start = max(0, i - width)
    end = min(len(text), i + len(needle) + width)
    return ("…" if start else "") + text[start:end].replace("\n", " ") + ("…" if end < len(text) else "")


async def backlinks(session: AsyncSession, resolver: Resolver, page: Page) -> tuple[list[Ref], list[Ref]]:
    """引用了本页的页面，以及正文中提到本页标题、但还没有建立链接的页面。"""
    rows = await session.execute(
        select(Page, PageContent.text)
        .join(PageLink, PageLink.source_id == Page.id)
        .join(PageContent, PageContent.page_id == Page.id, isouter=True)
        .where(PageLink.target_id == page.id, Page.deleted_at.is_(None))
        .order_by(Page.updated_at.desc())
    )
    linked: list[Ref] = []
    linked_ids = {page.id}
    for p, body in rows.all():
        linked_ids.add(p.id)
        if at_least(resolver.level(p.id), "view"):
            linked.append(Ref(p, snippet_around(body or "", page.title)))

    mentions: list[Ref] = []
    title = (page.title or "").strip()
    if len(title) >= 2:
        pattern = "%" + title.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = await session.execute(
            select(Page, PageContent.text)
            .join(PageContent, PageContent.page_id == Page.id)
            .where(PageContent.text.ilike(pattern), Page.deleted_at.is_(None), Page.id.notin_(linked_ids))
            .order_by(Page.updated_at.desc())
            .limit(100)
        )
        for p, body in rows.all():
            if len(mentions) >= 20:
                break
            if at_least(resolver.level(p.id), "view"):
                mentions.append(Ref(p, snippet_around(body or "", title)))
    return linked, mentions


async def graph(
    session: AsyncSession, resolver: Resolver, *, center: uuid.UUID | None = None, depth: int = 1,
    with_tags: bool = False, orphans: bool = True,
) -> dict:
    """关系图谱的节点与连线。center 不为空时只返回它周围 depth 层以内的页面。"""
    edges_raw = (await session.execute(
        select(PageLink.source_id, PageLink.target_id)
        .join(Page, Page.id == PageLink.source_id)
        .where(Page.deleted_at.is_(None))
    )).all()
    pages = {p.id: p for p in (await session.execute(
        select(Page).where(Page.deleted_at.is_(None), Page.is_template.is_(False))
    )).scalars()}

    def visible(pid: uuid.UUID) -> bool:
        return pid in pages and at_least(resolver.level(pid), "view")

    edges = [(s, t) for s, t in edges_raw if visible(s) and visible(t)]
    linked = {x for e in edges for x in e}
    # 普通页面和数据库都显示；数据库记录只在有链接时显示，避免图谱被大量记录淹没
    ids = {pid for pid, p in pages.items() if (p.kind != "row" or pid in linked) and visible(pid)}

    tags_by_page: dict[uuid.UUID, list[str]] = {}
    for pid, tag in (await session.execute(select(PageTag.page_id, PageTag.tag))).all():
        if pid in ids:
            tags_by_page.setdefault(pid, []).append(tag)

    if center is not None:
        adj: dict[uuid.UUID, set[uuid.UUID]] = {}
        for s, t in edges:
            adj.setdefault(s, set()).add(t)
            adj.setdefault(t, set()).add(s)
        keep = {center}
        queue = deque([(center, 0)])
        while queue:
            cur, d = queue.popleft()
            if d >= depth:
                continue
            for nxt in adj.get(cur, ()):
                if nxt not in keep:
                    keep.add(nxt)
                    queue.append((nxt, d + 1))
        ids &= keep
        if visible(center):
            ids.add(center)
    elif not orphans:
        ids &= linked

    degree: dict[uuid.UUID, int] = {}
    for s, t in edges:
        if s in ids and t in ids:
            degree[s] = degree.get(s, 0) + 1
            degree[t] = degree.get(t, 0) + 1
    if len(ids) > GRAPH_MAX_NODES:
        ids = set(sorted(ids, key=lambda x: -degree.get(x, 0))[:GRAPH_MAX_NODES])

    nodes = [
        {"id": str(pid), "title": pages[pid].title, "icon": pages[pid].icon, "kind": pages[pid].kind,
         "degree": degree.get(pid, 0), "tags": sorted(tags_by_page.get(pid, []))}
        for pid in ids
    ]
    out_edges = [{"source": str(s), "target": str(t), "kind": "link"} for s, t in edges if s in ids and t in ids]
    if with_tags:
        tag_nodes: dict[str, int] = {}
        for pid in ids:
            for tag in tags_by_page.get(pid, []):
                tag_nodes[tag] = tag_nodes.get(tag, 0) + 1
                out_edges.append({"source": str(pid), "target": f"tag:{tag}", "kind": "tag"})
        nodes += [{"id": f"tag:{t}", "title": f"#{t}", "icon": None, "kind": "tag", "degree": n, "tags": []}
                  for t, n in tag_nodes.items()]
    return {"nodes": nodes, "edges": out_edges}


async def tag_counts(session: AsyncSession, resolver: Resolver) -> list[dict]:
    rows = (await session.execute(
        select(PageTag.tag, PageTag.page_id).join(Page, Page.id == PageTag.page_id).where(Page.deleted_at.is_(None))
    )).all()
    counts: dict[str, int] = {}
    for tag, pid in rows:
        if at_least(resolver.level(pid), "view"):
            counts[tag] = counts.get(tag, 0) + 1
    return [{"name": t, "count": n} for t, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]


async def pages_with_tag(session: AsyncSession, resolver: Resolver, tag: str, limit: int = 200) -> list[tuple[Page, str]]:
    tag = normalize_tag(tag)
    # 「#项目」同时包含「#项目/研发」这类子标签
    rows = await session.execute(
        select(Page, PageContent.text)
        .join(PageTag, PageTag.page_id == Page.id)
        .join(PageContent, PageContent.page_id == Page.id, isouter=True)
        .where((PageTag.tag == tag) | PageTag.tag.like(re.sub(r"([%_\\])", r"\\\1", tag) + "/%"), Page.deleted_at.is_(None))
        .order_by(Page.updated_at.desc())
    )
    out, seen = [], set()
    for p, body in rows.all():
        if p.id in seen or not at_least(resolver.level(p.id), "view"):
            continue
        seen.add(p.id)
        out.append((p, snippet_around(body or "", "#" + tag)))
        if len(out) >= limit:
            break
    return out
