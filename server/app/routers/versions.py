"""页面历史版本：查看、手动保存、恢复。"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import collab_client, pagesvc
from ..content import doc_to_json, json_to_html
from ..db import get_session
from ..models import PageVersion, User
from ..permissions import require
from ..schemas import VersionOut
from ..security import current_user
from ..versions import snapshot
from ..ydoc_utils import doc_from_state

router = APIRouter(prefix="/api", tags=["versions"])


def _out(v: PageVersion, size: int | None = None) -> VersionOut:
    out = VersionOut.model_validate(v)
    out.size = size if size is not None else len(v.text or "")
    return out


@router.get("/pages/{page_id}/versions", response_model=list[VersionOut])
async def list_versions(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "view")
    rows = await session.execute(
        select(PageVersion.id, PageVersion.page_id, PageVersion.title, PageVersion.kind, PageVersion.created_by,
               PageVersion.created_at, func.length(PageVersion.text).label("size"))
        .where(PageVersion.page_id == page_id)
        .order_by(PageVersion.created_at.desc())
    )
    return [VersionOut(**r._mapping) for r in rows.all()]


@router.post("/pages/{page_id}/versions", response_model=VersionOut, status_code=201)
async def save_version(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "edit")
    state = await pagesvc.latest_state(session, page_id)
    if not state:
        raise HTTPException(400, "页面还没有内容")
    version = await snapshot(session, page_id, state, kind="manual", user_id=user.id)
    await session.commit()
    return _out(version)


async def _version(session: AsyncSession, user: User, version_id: uuid.UUID, level: str) -> PageVersion:
    v = await session.get(PageVersion, version_id)
    if v is None:
        raise HTTPException(404, "版本不存在")
    await pagesvc.live_page(session, v.page_id)
    await require(session, user, v.page_id, level)
    return v


@router.get("/versions/{version_id}")
async def get_version(version_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    v = await _version(session, user, version_id, "view")
    nodes = doc_to_json(doc_from_state(v.ydoc))
    return {**_out(v).model_dump(mode="json"), "html": json_to_html(nodes), "content": nodes}


@router.post("/versions/{version_id}/restore", response_model=VersionOut)
async def restore_version(version_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """恢复到某个版本：先把当前内容存为一个版本，再把选中版本的内容写入页面（正在编辑的人会实时看到）。"""
    v = await _version(session, user, version_id, "edit")
    page = await pagesvc.live_page(session, v.page_id)
    current = await pagesvc.latest_state(session, v.page_id)
    backup = await snapshot(session, v.page_id, current, kind="restore", user_id=user.id)
    nodes = doc_to_json(doc_from_state(v.ydoc))
    if v.title and v.title != page.title:
        page.title = v.title
    await session.commit()
    await collab_client.write_content(session, v.page_id, nodes, replace=True)
    return _out(backup or v)
