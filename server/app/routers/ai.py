import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import SUMMARY_PROMPT, LLMError, LLMProvider, get_provider, page_context_message
from ..db import get_session
from ..models import Page, PageContent, User
from ..schemas import AIStatus, ChatIn
from ..permissions import require
from ..security import current_user

router = APIRouter(prefix="/api/ai", tags=["ai"])


def _require_provider() -> LLMProvider:
    provider = get_provider()
    if provider is None:
        raise HTTPException(503, "AI 功能未启用，请在部署配置中设置 AI_ENABLED=true 并配置大模型地址")
    return provider


async def _page_context(session: AsyncSession, page_id: uuid.UUID, user: User) -> dict:
    page = await session.get(Page, page_id)
    if page is None or page.deleted_at is not None:
        raise HTTPException(404, "页面不存在")
    await require(session, user, page_id, "view")
    content = await session.get(PageContent, page_id)
    return page_context_message(page.title, content.text if content else "")


@router.get("/status", response_model=AIStatus)
async def status(_: User = Depends(current_user)):
    provider = get_provider()
    return AIStatus(enabled=provider is not None, model=provider.model if provider else None)


@router.post("/chat")
async def chat(body: ChatIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """通用对话接口。stream=true 时以 SSE（text/event-stream）逐段返回。"""
    provider = _require_provider()
    messages = [m.model_dump() for m in body.messages]
    if body.page_id is not None:
        messages.insert(0, await _page_context(session, body.page_id, user))

    if not body.stream:
        try:
            return {"content": await provider.chat(messages)}
        except LLMError as exc:
            raise HTTPException(502, str(exc)) from exc

    async def events():
        try:
            async for delta in provider.stream_chat(messages):
                yield f"data: {json.dumps({'content': delta}, ensure_ascii=False)}\n\n"
        except LLMError as exc:
            yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@router.post("/pages/{page_id}/summarize")
async def summarize(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    provider = _require_provider()
    messages = [await _page_context(session, page_id, user), {"role": "user", "content": SUMMARY_PROMPT}]
    try:
        return {"content": await provider.chat(messages)}
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
