"""对外分享链接：把页面以只读方式分享给没有账号的外部人员。

- 创建、撤销分享链接需要页面的“完全访问”权限；组织可以关闭对外分享、限制最长有效期、强制设置访问密码。
- 公开访问接口位于 /api/public/share/{token}，无需登录；设置了密码的链接需要先解锁，
  解锁后服务器下发一个只对该链接路径有效的短期 Cookie。
- 外部访问者只能看到分享范围内的页面，以及这些页面上的附件。
"""

import re
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import iterate_in_threadpool

from .. import audit, orgsettings, pagesvc
from ..config import get_settings
from ..content import doc_to_json, json_to_html
from ..db import get_session
from ..models import File as FileModel
from ..models import Page, ShareLink, User
from ..permissions import require
from ..security import current_user, hash_password, verify_password
from ..storage import get_storage
from ..ydoc_utils import doc_from_state

router = APIRouter(tags=["shares"])

SHARE_COOKIE = "weimian_share"


class ShareCreate(BaseModel):
    expires_days: int | None = Field(default=None, ge=0, le=3650)  # None / 0：长期有效
    password: str | None = Field(default=None, max_length=128)
    include_children: bool = False
    allow_download: bool = True


class ShareOut(BaseModel):
    id: uuid.UUID
    page_id: uuid.UUID
    token: str
    url: str
    created_at: datetime
    expires_at: datetime | None
    has_password: bool
    include_children: bool
    allow_download: bool
    view_count: int
    last_viewed_at: datetime | None
    active: bool


def _now() -> datetime:
    return datetime.now(UTC)


def _active(link: ShareLink) -> bool:
    return link.revoked_at is None and (link.expires_at is None or link.expires_at > _now())


def _out(link: ShareLink) -> ShareOut:
    return ShareOut(
        id=link.id, page_id=link.page_id, token=link.token, url=f"/s/{link.token}", created_at=link.created_at,
        expires_at=link.expires_at, has_password=bool(link.password_hash), include_children=link.include_children,
        allow_download=link.allow_download, view_count=link.view_count, last_viewed_at=link.last_viewed_at,
        active=_active(link),
    )


# ------------------------------------------------------------------ 管理（需登录）


@router.get("/api/pages/{page_id}/shares", response_model=list[ShareOut])
async def list_shares(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "full")
    rows = await session.execute(select(ShareLink).where(ShareLink.page_id == page_id).order_by(ShareLink.created_at.desc()))
    return [_out(r) for r in rows.scalars()]


@router.post("/api/pages/{page_id}/shares", response_model=ShareOut, status_code=201)
async def create_share(
    page_id: uuid.UUID, body: ShareCreate, request: Request,
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
):
    page = await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "full")
    org = await orgsettings.load(session)
    if not org["share_enabled"]:
        raise HTTPException(403, "管理员已关闭对外分享")
    days = body.expires_days or 0
    max_days = int(org["share_max_days"] or 0)
    if max_days and (days == 0 or days > max_days):
        raise HTTPException(400, f"分享链接的有效期不能超过 {max_days} 天")
    password = (body.password or "").strip()
    if org["share_require_password"] and not password:
        raise HTTPException(400, "组织要求对外分享必须设置访问密码")
    link = ShareLink(
        page_id=page_id, token=secrets.token_urlsafe(24), created_by=user.id,
        expires_at=_now() + timedelta(days=days) if days else None,
        password_hash=hash_password(password) if password else None,
        include_children=body.include_children, allow_download=body.allow_download,
    )
    session.add(link)
    await session.flush()
    audit.record(session, "share.create", user=user, request=request, target_type="page", target_id=page_id,
                 target_title=page.title, detail={"days": days, "password": bool(password), "children": body.include_children})
    await session.commit()
    await session.refresh(link)
    return _out(link)


@router.delete("/api/shares/{share_id}", status_code=204)
async def revoke_share(
    share_id: uuid.UUID, request: Request, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    link = await session.get(ShareLink, share_id)
    if link is None:
        raise HTTPException(404, "分享链接不存在")
    await require(session, user, link.page_id, "full")
    if link.revoked_at is None:
        link.revoked_at = _now()
        audit.record(session, "share.revoke", user=user, request=request, target_type="page", target_id=link.page_id)
        await session.commit()


@router.get("/api/shares", response_model=list[ShareOut])
async def all_shares(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """管理员查看组织内所有仍然有效的对外分享，便于集中审查与撤销。"""
    if user.role != "admin":
        raise HTTPException(403, "需要管理员权限")
    rows = await session.execute(
        select(ShareLink).where(ShareLink.revoked_at.is_(None)).order_by(ShareLink.created_at.desc()).limit(500)
    )
    return [_out(r) for r in rows.scalars() if _active(r)]


# ------------------------------------------------------------------ 公开访问（无需登录）


async def _live_link(session: AsyncSession, token: str) -> ShareLink:
    link = (await session.execute(select(ShareLink).where(ShareLink.token == token))).scalar_one_or_none()
    if link is None or not _active(link) or not await orgsettings.get(session, "share_enabled"):
        raise HTTPException(404, "分享链接不存在或已失效")
    page = await session.get(Page, link.page_id)
    if page is None or page.deleted_at is not None:
        raise HTTPException(404, "分享链接不存在或已失效")
    return link


def _unlock_claim(link: ShareLink) -> str:
    return jwt.encode({"share": str(link.id), "exp": int(time.time()) + 12 * 3600}, get_settings().secret_key, algorithm="HS256")


def _unlocked(link: ShareLink, request: Request) -> bool:
    if not link.password_hash:
        return True
    try:
        claims = jwt.decode(request.cookies.get(SHARE_COOKIE, ""), get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return False
    return claims.get("share") == str(link.id)


async def _scope(session: AsyncSession, link: ShareLink) -> list[uuid.UUID]:
    """分享范围内的页面（未删除），根页面在第一位。"""
    ids = [link.page_id]
    if link.include_children:
        ids += [i for i in await pagesvc.descendant_ids(session, link.page_id) if i != link.page_id]
    rows = await session.execute(select(Page.id).where(Page.id.in_(ids), Page.deleted_at.is_(None)))
    alive = set(rows.scalars())
    return [i for i in ids if i in alive]


_PAGE_LINK = re.compile(r'<a href="/p/([0-9a-fA-F-]{36})" data-type="pageLink"[^>]*>(.*?)</a>')
_FILE_SRC = re.compile(r'(src|href)="/api/files/([0-9a-fA-F-]{36})"')


@router.post("/api/public/share/{token}/unlock")
async def unlock_share(token: str, request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    from .. import throttle

    link = await _live_link(session, token)
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    password = str((body or {}).get("password") or "")
    ip = audit.client_ip(request) or ""
    key = f"share:{link.id}"
    wait = await throttle.locked_minutes(session, key, ip)
    if wait:
        raise HTTPException(429, f"尝试次数过多，请 {wait} 分钟后再试")
    if not link.password_hash or not verify_password(password, link.password_hash):
        await throttle.record_failure(session, key, ip)
        await session.commit()
        raise HTTPException(400, "访问密码错误")
    await throttle.clear(session, key)
    await session.commit()
    response.set_cookie(SHARE_COOKIE, _unlock_claim(link), max_age=12 * 3600, httponly=True, samesite="lax",
                        secure=get_settings().cookie_secure, path=f"/api/public/share/{token}")
    return {"ok": True}


@router.get("/api/public/share/{token}")
async def view_share(
    token: str, request: Request, page: uuid.UUID | None = None, session: AsyncSession = Depends(get_session)
):
    link = await _live_link(session, token)
    base = {"app_name": get_settings().app_name, "expires_at": link.expires_at}
    if not _unlocked(link, request):
        return {**base, "locked": True}
    scope = await _scope(session, link)
    target = page or link.page_id
    if target not in scope:
        raise HTTPException(404, "页面不在分享范围内")
    p = await session.get(Page, target)
    if p.kind == "database":
        html = "<p>数据库页面暂不支持对外分享内容，请导出后发送。</p>"
    else:
        nodes = doc_to_json(doc_from_state(await pagesvc.latest_state(session, target)))
        html = json_to_html(nodes)
        allowed = {str(i) for i in scope}

        def relink(m: re.Match) -> str:
            pid, label = m.group(1), m.group(2)
            if pid in allowed:
                return f'<a href="/s/{token}?page={pid}" data-type="pageLink">{label}</a>'
            return f'<span class="share-private">{label}</span>'

        html = _PAGE_LINK.sub(relink, html)
        html = _FILE_SRC.sub(lambda m: f'{m.group(1)}="/api/public/share/{token}/files/{m.group(2)}"', html)

    children = []
    if link.include_children:
        rows = await session.execute(
            select(Page.id, Page.title, Page.icon).where(Page.parent_id == target, Page.id.in_(scope)).order_by(Page.position)
        )
        children = [{"id": r.id, "title": r.title or "无标题", "icon": r.icon} for r in rows]
    breadcrumb = []
    if target != link.page_id:
        chain = await pagesvc.ancestor_ids(session, target)
        if link.page_id in chain:
            chain = chain[chain.index(link.page_id):]
            rows = {r.id: r for r in (await session.execute(select(Page.id, Page.title).where(Page.id.in_(chain))))}
            breadcrumb = [{"id": i, "title": rows[i].title or "无标题"} for i in chain if i in rows]
    attachments = []
    if link.allow_download:
        rows = await session.execute(
            select(FileModel).where(FileModel.page_id == target, ~FileModel.mime.startswith("image/")).order_by(FileModel.created_at)
        )
        attachments = [{"id": f.id, "name": f.name, "size": f.size, "url": f"/api/public/share/{token}/files/{f.id}"}
                       for f in rows.scalars()]

    await session.execute(update(ShareLink).where(ShareLink.id == link.id)
                          .values(view_count=ShareLink.view_count + 1, last_viewed_at=_now()))
    audit.record(session, "share.view", request=request, target_type="page", target_id=target, target_title=p.title,
                 detail={"share": str(link.id)})
    await session.commit()
    return {
        **base, "locked": False, "id": p.id, "title": p.title or "无标题", "icon": p.icon,
        "updated_at": p.updated_at, "html": html, "children": children, "breadcrumb": breadcrumb,
        "attachments": attachments, "root_id": link.page_id,
    }


@router.get("/api/public/share/{token}/files/{file_id}")
async def share_file(token: str, file_id: uuid.UUID, request: Request, session: AsyncSession = Depends(get_session)):
    link = await _live_link(session, token)
    if not _unlocked(link, request):
        raise HTTPException(403, "请先输入访问密码")
    record = await session.get(FileModel, file_id)
    storage = get_storage()
    if record is None or record.page_id is None or record.page_id not in await _scope(session, link):
        raise HTTPException(404, "文件不存在")
    is_image = record.mime.startswith("image/")
    if not is_image and not link.allow_download:
        raise HTTPException(403, "该分享不允许下载附件")
    if not await storage.exists(record.storage_key):
        raise HTTPException(404, "文件不存在")
    if not is_image:
        audit.record(session, "share.download", request=request, target_type="file", target_id=record.id,
                     target_title=record.name, detail={"share": str(link.id)})
        await session.commit()
    headers = {
        "Content-Disposition": f"{'inline' if is_image else 'attachment'}; filename*=UTF-8''{quote(record.name)}",
        "Content-Length": str(record.size),
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }
    # 图片按原类型显示（SVG 除外，避免脚本执行），其余一律作为下载
    media = record.mime if is_image and record.mime != "image/svg+xml" else "application/octet-stream"
    return StreamingResponse(iterate_in_threadpool(storage.open(record.storage_key)), media_type=media, headers=headers)
