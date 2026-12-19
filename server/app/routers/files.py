import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import iterate_in_threadpool

from .. import audit, jobs
from ..config import get_settings
from ..db import get_session
from ..models import File as FileModel
from ..models import Page, User
from ..schemas import FileOut, FileText
from ..permissions import require
from ..security import current_user
from ..storage import get_storage

router = APIRouter(prefix="/api/files", tags=["files"])

# 这些类型可以在浏览器里直接预览，其余类型一律以附件方式下载
_INLINE_PREFIXES = ("image/", "video/", "audio/")
_INLINE_TYPES = {"application/pdf", "text/plain"}


def _out(f: FileModel) -> FileOut:
    out = FileOut.model_validate(f)
    out.url = f"/api/files/{f.id}"
    if f.thumbnail_key:
        out.thumbnail_url = f"/api/files/{f.id}/thumbnail"
    out.text_length = len(f.extracted_text or "")
    return out


async def _readable(session: AsyncSession, user: User, file_id: uuid.UUID) -> FileModel:
    record = await session.get(FileModel, file_id)
    if record is None:
        raise HTTPException(404, "文件不存在")
    if record.page_id is not None:
        # 附件跟随所在页面的权限
        await require(session, user, record.page_id, "view")
    elif record.uploaded_by != user.id and user.role != "admin":
        raise HTTPException(404, "文件不存在")
    return record


@router.post("", response_model=FileOut, status_code=201)
async def upload(
    file: UploadFile = File(...),
    page_id: uuid.UUID | None = Form(default=None),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    settings = get_settings()
    size = file.size
    if size is None:
        file.file.seek(0, 2)
        size = file.file.tell()
    file.file.seek(0)
    if size > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"文件不能超过 {settings.max_upload_mb} MB")
    if page_id is not None:
        page = await session.get(Page, page_id)
        if page is None or page.deleted_at is not None:
            raise HTTPException(404, "页面不存在")
        await require(session, user, page_id, "edit")

    file_id = uuid.uuid4()
    key = f"{file_id.hex[:2]}/{file_id.hex}"
    mime = file.content_type or "application/octet-stream"
    await get_storage().put(key, file.file, size, mime)

    record = FileModel(
        id=file_id,
        name=(file.filename or "未命名文件")[:500],
        mime=mime,
        size=size,
        storage_key=key,
        page_id=page_id,
        uploaded_by=user.id,
    )
    session.add(record)
    # 后台解析：文字提取 / OCR / 语音转写 / 缩略图
    jobs.enqueue(session, "file.process", {"file_id": str(file_id)})
    await session.commit()
    await session.refresh(record)
    return _out(record)


@router.get("/page/{page_id}", response_model=list[FileOut])
async def page_files(page_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """页面中的附件及其解析状态。"""
    await require(session, user, page_id, "view")
    rows = await session.execute(select(FileModel).where(FileModel.page_id == page_id).order_by(FileModel.created_at.desc()).limit(500))
    return [_out(f) for f in rows.scalars()]


@router.get("/{file_id}/info", response_model=FileOut)
async def file_info(file_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return _out(await _readable(session, user, file_id))


@router.get("/{file_id}/text", response_model=FileText)
async def file_text(file_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    f = await _readable(session, user, file_id)
    return FileText(id=f.id, name=f.name, status=f.status, text_source=f.text_source, text=f.extracted_text or "")


@router.post("/{file_id}/reprocess", response_model=FileOut)
async def reprocess(file_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    f = await _readable(session, user, file_id)
    if f.page_id is not None:
        await require(session, user, f.page_id, "edit")
    if f.status not in ("pending", "processing"):
        f.status = "pending"
        f.error = None
        jobs.enqueue(session, "file.process", {"file_id": str(f.id)})
        await session.commit()
        await session.refresh(f)
    return _out(f)


@router.get("/{file_id}/thumbnail")
async def thumbnail(file_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    f = await _readable(session, user, file_id)
    storage = get_storage()
    if not f.thumbnail_key or not await storage.exists(f.thumbnail_key):
        raise HTTPException(404, "没有缩略图")
    headers = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}
    return StreamingResponse(iterate_in_threadpool(storage.open(f.thumbnail_key)), media_type="image/jpeg", headers=headers)


@router.get("/{file_id}")
async def download(
    file_id: uuid.UUID, request: Request, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    record = await session.get(FileModel, file_id)
    storage = get_storage()
    if record is None or not await storage.exists(record.storage_key):
        raise HTTPException(404, "文件不存在")
    if record.page_id is not None:
        # 附件跟随所在页面的权限
        await require(session, user, record.page_id, "view")
    # 图片在页面中显示时也会请求这里，只记录非图片的下载
    if not record.mime.startswith("image/"):
        audit.record(session, "file.download", user=user, request=request, target_type="file", target_id=record.id, target_title=record.name)
        await session.commit()
    inline = record.mime.startswith(_INLINE_PREFIXES) or record.mime in _INLINE_TYPES
    disposition = "inline" if inline else "attachment"
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(record.name)}",
        "Content-Length": str(record.size),
        "Cache-Control": "private, max-age=86400",
        "X-Content-Type-Options": "nosniff",
    }
    media_type = record.mime if inline else "application/octet-stream"
    stream = iterate_in_threadpool(storage.open(record.storage_key))
    return StreamingResponse(stream, media_type=media_type, headers=headers)
