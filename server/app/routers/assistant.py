"""第四阶段：知识问答（检索增强，带引用）与写作助手。均以 SSE 流式返回。"""

import json
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import pagesvc, semantic
from ..ai import ASK_SYSTEM, WRITE_PROMPTS, LLMError, LLMProvider, get_provider, write_messages
from ..config import get_settings
from ..db import get_session
from ..models import File, Page, User
from ..permissions import Resolver, require, subject_for
from ..schemas import ChatMessage
from ..security import current_user

router = APIRouter(prefix="/api/ai", tags=["ai"])
NO_ANSWER = "知识库中没有找到与这个问题相关的内容。可以换个说法，或者确认相关文档是否已共享给你。"


def _provider() -> LLMProvider:
    provider = get_provider()
    if provider is None:
        raise HTTPException(503, "AI 功能未启用，请在部署配置中设置 AI_ENABLED=true 并配置大模型地址")
    return provider


def _sse(obj) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


def _stream(gen: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(gen, media_type="text/event-stream", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=12)
    # 只在某个页面及其子页面中查找
    page_id: uuid.UUID | None = None
    stream: bool = True


class Source(BaseModel):
    n: int
    page_id: uuid.UUID
    title: str
    icon: str | None
    file_id: uuid.UUID | None = None
    file_name: str | None = None
    snippet: str
    match: list[str]


async def _sources(session: AsyncSession, user: User, body: AskIn) -> tuple[list[Source], str]:
    s = get_settings()
    resolver = await Resolver.load(session, await subject_for(session, user))
    scope = None
    if body.page_id is not None:
        await pagesvc.live_page(session, body.page_id)
        await require(session, user, body.page_id, "view")
        scope = set(await pagesvc.descendant_ids(session, body.page_id))
    # 结合上一轮问题，处理「那它的截止时间呢」这类追问
    query = body.question
    last_user = [m.content for m in body.history if m.role == "user"][-1:]
    if last_user and len(body.question) < 30:
        query = f"{last_user[0]} {body.question}"
    passages = await semantic.retrieve(session, resolver, query, top_k=s.rag_top_k, page_ids=scope)
    if not passages:
        return [], ""
    pages = {p.id: p for p in (await session.execute(select(Page).where(Page.id.in_({x.page_id for x in passages})))).scalars()}
    fids = {x.file_id for x in passages if x.file_id}
    files = {f.id: f for f in (await session.execute(select(File).where(File.id.in_(fids)))).scalars()} if fids else {}
    sources, parts, used = [], [], 0
    for p in passages:
        page = pages.get(p.page_id)
        if page is None:
            continue
        f = files.get(p.file_id) if p.file_id else None
        n = len(sources) + 1
        label = f"《{page.title or '无标题'}》" + (f"附件「{f.name}」" if f else "")
        block = f"[{n}] {label}\n{p.text}"
        if used + len(block) > s.rag_max_context_chars and sources:
            break
        used += len(block)
        parts.append(block)
        sources.append(Source(n=n, page_id=page.id, title=page.title, icon=page.icon, file_id=f.id if f else None,
                              file_name=f.name if f else None, snippet=p.text[:240], match=sorted(p.via)))
    return sources, "\n\n".join(parts)


@router.post("/ask")
async def ask(body: AskIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """知识问答：在当前用户有权查看的页面和附件中检索，再由大模型作答并标注引用。"""
    provider = _provider()
    sources, context = await _sources(session, user, body)
    payload = [x.model_dump(mode="json") for x in sources]
    messages = [{"role": "system", "content": ASK_SYSTEM.format(app=get_settings().app_name, context=context)}]
    messages += [m.model_dump() for m in body.history[-8:]]
    messages.append({"role": "user", "content": body.question})

    if not body.stream:
        if not sources:
            return {"answer": NO_ANSWER, "sources": []}
        try:
            return {"answer": await provider.chat(messages), "sources": payload}
        except LLMError as exc:
            raise HTTPException(502, str(exc)) from exc

    async def gen():
        yield _sse({"sources": payload})
        if not sources:
            yield _sse({"content": NO_ANSWER})
        else:
            try:
                async for delta in provider.stream_chat(messages):
                    yield _sse({"content": delta})
            except LLMError as exc:
                yield _sse({"error": str(exc)})
        yield "data: [DONE]\n\n"

    return _stream(gen())


class WriteIn(BaseModel):
    action: str = Field(pattern="^(" + "|".join(WRITE_PROMPTS) + ")$")
    text: str = Field(min_length=1, max_length=50_000)
    context: str = Field(default="", max_length=50_000)
    instruction: str = Field(default="", max_length=2000)
    language: str = Field(default="英文", max_length=20)
    page_id: uuid.UUID | None = None


@router.post("/write")
async def write(body: WriteIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """写作助手：续写、润色、纠错、缩写、扩写、摘要、翻译、大纲、自定义指令。"""
    provider = _provider()
    if body.action == "custom" and not body.instruction.strip():
        raise HTTPException(400, "请填写要求")
    if body.page_id is not None:
        await require(session, user, body.page_id, "view")
    messages = write_messages(body.action, body.text, context=body.context, instruction=body.instruction,
                              language=body.language, app=get_settings().app_name)

    async def gen():
        try:
            async for delta in provider.stream_chat(messages):
                yield _sse({"content": delta})
        except LLMError as exc:
            yield _sse({"error": str(exc)})
        yield "data: [DONE]\n\n"

    return _stream(gen())


@router.get("/capabilities")
async def capabilities(_: User = Depends(current_user)):
    s = get_settings()
    return {"chat": s.ai_enabled, "semantic_search": s.embedding_enabled, "embedding_model": s.embedding_model if s.embedding_enabled else None,
            "actions": list(WRITE_PROMPTS)}


