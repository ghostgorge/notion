import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import iterate_in_threadpool

from ..config import get_settings
from ..db import get_session
from ..models import File as FileModel
from ..models import Page, User
from ..schemas import FileOut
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
    return out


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
    await session.commit()
    await session.refresh(record)
    return _out(record)


@router.get("/{file_id}")
async def download(file_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    record = await session.get(FileModel, file_id)
    storage = get_storage()
    if record is None or not await storage.exists(record.storage_key):
        raise HTTPException(404, "文件不存在")
    if record.page_id is not None:
        # 附件跟随所在页面的权限
        await require(session, user, record.page_id, "view")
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
