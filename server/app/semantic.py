"""语义检索：页面与附件文字切分成片段、调用向量模型、混合检索（关键词 + 向量）。

  索引：worker 任务 index.page / index.file。页面编辑结束（协同快照）、附件解析完成、
        接口写入正文后排队；另有定期巡检补齐遗漏，未变化的内容不会重复向量化。
  检索：向量（pgvector 余弦距离，HNSW 索引）与关键词两路召回，用 RRF 融合排序，
        最后按当前用户的页面权限过滤。
"""

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from . import jobs
from .config import get_settings
from .dbschema import text_value
from .models import Chunk, File, Job, Page, PageContent
from .permissions import Resolver, at_least

log = logging.getLogger("weimian.semantic")

# 测试时替换为 httpx.MockTransport
transport: httpx.AsyncBaseTransport | None = None
RRF_K = 60


class EmbeddingError(RuntimeError):
    pass


def enabled() -> bool:
    return get_settings().embedding_enabled


# ------------------------------------------------------------------ 向量模型


async def embed(texts: list[str]) -> list[list[float]]:
    s = get_settings()
    base = (s.embedding_base_url or s.ai_base_url).rstrip("/")
    key = s.embedding_api_key or s.ai_api_key
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    out: list[list[float]] = []
    try:
        async with httpx.AsyncClient(timeout=s.embedding_timeout, transport=transport) as client:
            for i in range(0, len(texts), max(1, s.embedding_batch)):
                batch = texts[i : i + s.embedding_batch]
                resp = await client.post(f"{base}/embeddings", headers=headers, json={"model": s.embedding_model, "input": batch})
                resp.raise_for_status()
                data = sorted(resp.json()["data"], key=lambda d: d.get("index", 0))
                out += [d["embedding"] for d in data]
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        raise EmbeddingError(f"向量模型调用失败：{exc}") from exc
    for v in out:
        if len(v) != s.embedding_dim:
            raise EmbeddingError(f"向量维度为 {len(v)}，与配置 EMBEDDING_DIM={s.embedding_dim} 不一致")
    if len(out) != len(texts):
        raise EmbeddingError("向量模型返回的数量不正确")
    return out


# ------------------------------------------------------------------ 切分


def chunk_text(content: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    """按段落累积到约 size 个字符；超长段落按句子再切；相邻片段保留少量重叠。"""
    s = get_settings()
    size = size or s.chunk_size
    overlap = s.chunk_overlap if overlap is None else overlap
    pieces: list[str] = []
    for para in re.split(r"\n\s*\n|\n", content):
        para = para.strip()
        if not para:
            continue
        while len(para) > size:
            cut = max((para.rfind(p, 0, size) for p in "。！？；.!?;"), default=-1)
            cut = cut + 1 if cut > size // 3 else size
            pieces.append(para[:cut])
            para = para[cut:].strip()
        if para:
            pieces.append(para)
    chunks: list[str] = []
    cur = ""
    for p in pieces:
        if cur and len(cur) + len(p) + 1 > size:
            chunks.append(cur)
            tail = cur[-overlap:] if overlap else ""
            cur = (tail + "\n" + p) if tail else p
        else:
            cur = f"{cur}\n{p}" if cur else p
    if cur.strip():
        chunks.append(cur)
    return chunks


def _hash(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


# ------------------------------------------------------------------ 索引


async def page_source(session: AsyncSession, page: Page) -> str:
    parts = [page.title or ""]
    if page.kind == "row" and page.parent_id:
        db = await session.get(Page, page.parent_id)
        schema = db.db_schema if db else None
        for prop in (schema or {}).get("properties", []):
            if prop["type"] in ("title", "rollup", "formula", "relation", "created_time", "updated_time", "created_by", "person"):
                continue
            v = text_value(schema, prop["id"], (page.properties or {}).get(prop["id"]))
            if v:
                parts.append(f"{prop['name']}：{v}")
    content = await session.get(PageContent, page.id)
    if content and content.text:
        parts.append(content.text)
    return "\n".join(p for p in parts if p).strip()


async def _replace_chunks(session: AsyncSession, page_id: uuid.UUID, file_id: uuid.UUID | None, title: str, content: str) -> int:
    digest = _hash(content)
    cond = [Chunk.page_id == page_id, Chunk.file_id.is_(None) if file_id is None else Chunk.file_id == file_id]
    old = (await session.execute(select(Chunk.source_hash, Chunk.embedding.is_(None)).where(*cond).limit(1))).first()
    if old is not None and old[0] == digest and not (enabled() and old[1]):
        return 0  # 内容未变化
    await session.execute(delete(Chunk).where(*cond))
    pieces = chunk_text(content) if content.strip() else []
    vectors: list[list[float] | None] = [None] * len(pieces)
    if pieces and enabled():
        # 片段带上标题再向量化，检索「某某制度的报销标准」这类问题更准确
        vectors = await embed([f"{title}\n{p}" if title else p for p in pieces])
    for i, (piece, vec) in enumerate(zip(pieces, vectors)):
        session.add(Chunk(page_id=page_id, file_id=file_id, ord=i, text=piece, source_hash=digest, embedding=vec))
    return len(pieces)


async def index_page(session: AsyncSession, page_id: uuid.UUID) -> int:
    page = await session.get(Page, page_id)
    if page is None:
        return 0
    content = await session.get(PageContent, page_id)
    if content is not None:
        content.indexed_at = datetime.now(UTC)
    if page.deleted_at is not None or page.kind == "database":
        await session.execute(delete(Chunk).where(Chunk.page_id == page_id, Chunk.file_id.is_(None)))
        return 0
    return await _replace_chunks(session, page.id, None, page.title, await page_source(session, page))


async def index_file(session: AsyncSession, file_id: uuid.UUID) -> int:
    f = await session.get(File, file_id)
    if f is None or f.page_id is None:
        return 0
    page = await session.get(Page, f.page_id)
    title = f"{page.title if page else ''} · 附件 {f.name}"
    return await _replace_chunks(session, f.page_id, f.id, title, f.extracted_text or "")


async def _schedule(session: AsyncSession, type_: str, key: str, value: str, delay: float) -> None:
    """同一对象已在排队时不重复排队，只把执行时间提前到两者中较早的一个。"""
    run_at = datetime.now(UTC) + timedelta(seconds=delay)
    job = (await session.execute(
        select(Job).where(Job.type == type_, Job.status == "queued", Job.payload[key].astext == value).limit(1)
    )).scalar_one_or_none()
    if job is None:
        jobs.enqueue(session, type_, {key: value}, delay=delay)
    elif job.run_at > run_at:
        job.run_at = run_at


async def schedule_page(session: AsyncSession, page_id: uuid.UUID, delay: float = 5) -> None:
    """排队重建页面索引（短时间内多次修改只索引一次）。调用方负责提交事务。"""
    await _schedule(session, "index.page", "page_id", str(page_id), delay)


async def schedule_file(session: AsyncSession, file_id: uuid.UUID) -> None:
    await _schedule(session, "index.file", "file_id", str(file_id), 0)


async def sweep(session: AsyncSession, limit: int = 300) -> int:
    """补齐遗漏：正文比索引新的页面、尚未向量化的片段。返回排队的数量。"""
    rows = await session.execute(
        select(Page.id)
        .join(PageContent, PageContent.page_id == Page.id)
        .where(Page.deleted_at.is_(None), Page.kind != "database",
               or_(PageContent.indexed_at.is_(None), PageContent.updated_at > PageContent.indexed_at,
                   Page.updated_at > PageContent.indexed_at))
        .limit(limit)
    )
    ids = [r[0] for r in rows]
    if enabled():
        missing = await session.execute(select(Chunk.page_id, Chunk.file_id).where(Chunk.embedding.is_(None)).distinct().limit(limit))
        for page_id, file_id in missing:
            if file_id is None:
                ids.append(page_id)
            else:
                await schedule_file(session, file_id)
    for pid in dict.fromkeys(ids):
        await schedule_page(session, pid, delay=0)
    # 已删除页面的片段
    await session.execute(delete(Chunk).where(Chunk.page_id.in_(select(Page.id).where(Page.deleted_at < datetime.now(UTC) - timedelta(days=1)))))
    return len(ids)


async def reset(session: AsyncSession) -> None:
    """清空全部片段（更换向量模型后使用），随后由巡检重新建立。"""
    await session.execute(delete(Chunk))


# ------------------------------------------------------------------ 检索


@dataclass
class Passage:
    chunk_id: uuid.UUID
    page_id: uuid.UUID
    file_id: uuid.UUID | None
    text: str
    score: float = 0.0
    via: set = field(default_factory=set)


def _terms(q: str) -> list[str]:
    """查询词：英文单词 / 数字；中文按二字切分（不依赖分词库）。"""
    out: list[str] = []
    for tok in re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]+", q):
        if re.match(r"[\u4e00-\u9fff]", tok):
            if len(tok) <= 2:
                out.append(tok)
            else:
                out += [tok[i : i + 2] for i in range(len(tok) - 1)]
        else:
            out.append(tok.lower())
    stop = {"什么", "怎么", "如何", "哪些", "是否", "可以", "我们", "一下", "多少", "the", "and", "what", "how"}
    return [t for t in dict.fromkeys(out) if t not in stop][:24]


def _like(t: str) -> str:
    return "%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


async def _keyword(session: AsyncSession, q: str, limit: int, page_ids: set | None) -> list[Passage]:
    terms = _terms(q)
    if not terms:
        return []
    stmt = (
        select(Chunk.id, Chunk.page_id, Chunk.file_id, Chunk.text)
        .join(Page, Page.id == Chunk.page_id)
        .where(Page.deleted_at.is_(None), or_(*[Chunk.text.ilike(_like(t)) for t in terms]))
        .limit(600)
    )
    if page_ids is not None:
        stmt = stmt.where(Chunk.page_id.in_(page_ids))
    found = []
    for cid, pid, fid, body in (await session.execute(stmt)).all():
        low = body.lower()
        hits = sum(1 for t in terms if t in low)
        found.append((hits / len(terms), Passage(cid, pid, fid, body)))
    found.sort(key=lambda x: -x[0])
    return [p for _, p in found[:limit]]


async def _vector(session: AsyncSession, q: str, limit: int, page_ids: set | None) -> list[Passage]:
    [vec] = await embed([q])
    dist = Chunk.embedding.cosine_distance(vec)
    stmt = (
        select(Chunk.id, Chunk.page_id, Chunk.file_id, Chunk.text, dist.label("d"))
        .join(Page, Page.id == Chunk.page_id)
        .where(Page.deleted_at.is_(None), Chunk.embedding.is_not(None))
        .order_by(dist)
        .limit(limit)
    )
    if page_ids is not None:
        stmt = stmt.where(Chunk.page_id.in_(page_ids))
    # 提高 HNSW 的召回（默认 40）
    await session.execute(text("SET LOCAL hnsw.ef_search = 200"))
    return [Passage(cid, pid, fid, body, score=1 - float(d)) for cid, pid, fid, body, d in (await session.execute(stmt)).all()]


async def retrieve(
    session: AsyncSession, resolver: Resolver, q: str, *, top_k: int, page_ids: set | None = None, candidates: int = 200
) -> list[Passage]:
    """混合检索并按权限过滤，返回融合排序后的片段。"""
    lists: list[tuple[str, list[Passage]]] = [("keyword", await _keyword(session, q, candidates, page_ids))]
    if enabled():
        try:
            lists.append(("semantic", await _vector(session, q, candidates, page_ids)))
        except EmbeddingError as exc:
            log.warning("语义检索不可用，仅使用关键词：%s", exc)
    merged: dict[uuid.UUID, Passage] = {}
    for name, items in lists:
        rank = 0
        for p in items:
            if not at_least(resolver.level(p.page_id), "view"):
                continue
            rank += 1
            cur = merged.setdefault(p.chunk_id, Passage(p.chunk_id, p.page_id, p.file_id, p.text))
            cur.score += 1 / (RRF_K + rank)
            cur.via.add(name)
    return sorted(merged.values(), key=lambda p: -p.score)[:top_k]
