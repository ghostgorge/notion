"""接口服务 → 协同服务的内部调用。

协同服务把正在编辑的文档保存在内存里，每 2 秒写回数据库。接口服务需要「最新内容」（导出、存为版本、
另存为模板）或要「改写内容」（恢复版本、开放接口追加内容）时，通过这里请协同服务处理，
这样正在编辑的人能实时看到变化，也不会被覆盖。协同服务不可用时退回直接读写数据库。
"""

import hashlib
import hmac
import logging
import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import PageContent

log = logging.getLogger("weimian.collab_client")

# 测试时可替换为 httpx.ASGITransport(app=collab.app)，直接调用进程内的协同服务
transport: httpx.AsyncBaseTransport | None = None


def internal_token() -> str:
    return hmac.new(get_settings().secret_key.encode(), b"weimian-collab-internal", hashlib.sha256).hexdigest()


async def _call(page_id: uuid.UUID, action: str, payload: dict | None = None) -> dict | None:
    url = f"{get_settings().collab_internal_url.rstrip('/')}/internal/pages/{page_id}/{action}"
    try:
        async with httpx.AsyncClient(timeout=10, transport=transport) as client:
            resp = await client.post(url, json=payload or {}, headers={"X-Internal-Token": internal_token()})
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPError as exc:
        log.info("协同服务内部调用失败（%s %s）：%s", action, page_id, exc)
        return None


async def flush(page_id: uuid.UUID) -> None:
    """让协同服务立即把内存中的最新内容写回数据库。"""
    await _call(page_id, "flush")


async def write_content(session: AsyncSession, page_id: uuid.UUID, nodes: list[dict], replace: bool = True) -> None:
    """替换（或追加）页面内容。正在编辑的人会实时看到变化。"""
    result = await _call(page_id, "replace" if replace else "append", {"nodes": nodes})
    if result is not None:
        return
    # 协同服务不可用：直接写数据库
    from .content import write_json
    from .ydoc_utils import doc_from_state, extract_text

    content = await session.get(PageContent, page_id)
    doc = doc_from_state(content.ydoc if content else None)
    write_json(doc, nodes, replace=replace)
    if content is None:
        content = PageContent(page_id=page_id)
        session.add(content)
    content.ydoc = doc.get_update()
    content.text = extract_text(doc)
    await session.commit()
