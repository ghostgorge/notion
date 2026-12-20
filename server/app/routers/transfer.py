"""模板、导入与导出。"""

import base64
import csv
import io
import re
import uuid
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .. import audit, links, pagesvc
from ..config import get_settings
from ..content import (
    data_uri,
    doc_to_json,
    docx_to_json,
    html_document,
    html_to_json,
    json_to_docx,
    json_to_html,
    json_to_markdown,
    markdown_to_json,
    text_to_json,
)
from ..dbschema import COLORS, new_id
from ..models import File as FileModel
from ..models import Page, User
from ..permissions import Resolver, at_least, require, subject_for
from ..schemas import PageOut
from ..security import current_user
from ..storage import get_storage
from ..templates import builtin_list
from ..ydoc_utils import doc_from_state
from ..db import get_session

router = APIRouter(prefix="/api", tags=["transfer"])

_FILE_SRC = re.compile(r"^/api/files/([0-9a-fA-F-]{36})$")


# ------------------------------------------------------------------ 模板


@router.get("/templates")
async def list_templates(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """内置模板 + 被标记为模板的页面（有权查看的）。"""
    r = await Resolver.load(session, await subject_for(session, user))
    rows = await session.execute(
        select(Page).where(Page.is_template.is_(True), Page.deleted_at.is_(None), Page.kind != "row").order_by(Page.title)
    )
    custom = [pagesvc.page_out(p, r).model_dump(mode="json") for p in rows.scalars() if at_least(r.level(p.id), "view")]
    return {"builtin": builtin_list(), "custom": custom}


# ------------------------------------------------------------------ 导入


async def _store_inline_images(session: AsyncSession, user: User, page_id: uuid.UUID, nodes: list[dict]) -> None:
    """把内容中 data: 形式的图片（Word 中的图片）保存为附件，改为站内地址。"""
    storage = get_storage()

    async def walk(items: list[dict]) -> None:
        for n in items:
            if n.get("type") == "image":
                src = (n.get("attrs") or {}).get("src", "")
                m = re.match(r"^data:([\w/+.-]+);base64,(.*)$", src, re.S)
                if m:
                    data = base64.b64decode(m.group(2))
                    file_id = uuid.uuid4()
                    key = f"{file_id.hex[:2]}/{file_id.hex}"
                    await storage.put(key, io.BytesIO(data), len(data), m.group(1))
                    ext = m.group(1).split("/")[-1]
                    session.add(FileModel(id=file_id, name=f"image.{ext}", mime=m.group(1), size=len(data), storage_key=key, page_id=page_id, uploaded_by=user.id))
                    n["attrs"]["src"] = f"/api/files/{file_id}"
            if n.get("content"):
                await walk(n["content"])

    await walk(nodes)


_NUM = re.compile(r"^-?\d+(\.\d+)?$")
_DATE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T](\d{1,2}):(\d{2}))?")
_BOOL = {"是": True, "否": False, "true": True, "false": False, "yes": True, "no": False, "✓": True, "✔": True, "√": True, "×": False}


def _norm_date(v: str) -> str | None:
    m = _DATE.match(v.strip())
    if not m:
        return None
    y, mo, d, h, mi = m.groups()
    try:
        datetime(int(y), int(mo), int(d))
    except ValueError:
        return None
    out = f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    if h is not None:
        out += f"T{int(h):02d}:{mi}"
    return out


def infer_table(header: list[str], rows: list[list[str]]) -> tuple[dict, list[dict]]:
    """根据表头和数据推断字段类型：数字、日期、是/否、链接、单选、多选、文本；第一列作为标题。"""
    width = max([len(header)] + [len(r) for r in rows]) if (header or rows) else 0
    header = [(h or "").strip() or f"列 {i + 1}" for i, h in enumerate(header + [""] * (width - len(header)))]
    rows = [[(c if c is not None else "") for c in r] + [""] * (width - len(r)) for r in rows]
    props = [{"id": "title", "name": header[0] if header else "名称", "type": "title"}]
    converters = []
    for col in range(1, width):
        values = [str(r[col]).strip() for r in rows if str(r[col]).strip()]
        pid = new_id()
        prop = {"id": pid, "name": header[col], "type": "text"}
        conv = lambda v: v  # noqa: E731
        if values and all(_NUM.match(v.replace(",", "")) for v in values):
            prop["type"] = "number"

            def conv(v):
                f = float(v.replace(",", ""))
                return int(f) if f.is_integer() else f
        elif values and all(_norm_date(v) for v in values):
            prop["type"] = "date"
            conv = _norm_date
        elif values and all(v.lower() in _BOOL for v in values):
            prop["type"] = "checkbox"
            conv = lambda v: _BOOL[v.lower()]  # noqa: E731
        elif values and all(re.match(r"^https?://", v) for v in values):
            prop["type"] = "url"
        else:
            parts = [p.strip() for v in values for p in re.split(r"[,，、;；]", v) if p.strip()]
            multi = any(re.search(r"[,，、;；]", v) for v in values)
            distinct = list(dict.fromkeys(parts if multi else values))
            # 有重复取值、取值不多且较短时视为单选 / 多选
            pool = parts if multi else values
            if values and len(distinct) <= 20 and len(distinct) < len(pool) and all(len(d) <= 40 for d in distinct):
                options = [{"id": new_id("o"), "name": d, "color": COLORS[i % len(COLORS)]} for i, d in enumerate(distinct)]
                by_name = {o["name"]: o["id"] for o in options}
                prop["type"] = "multi_select" if multi else "select"
                prop["options"] = options
                if multi:
                    conv = lambda v, m=by_name: [m[p.strip()] for p in re.split(r"[,，、;；]", v) if p.strip() in m]  # noqa: E731
                else:
                    conv = lambda v, m=by_name: m.get(v)  # noqa: E731
        props.append(prop)
        converters.append((pid, conv))
    out_rows = []
    for r in rows:
        if not any(str(c).strip() for c in r):
            continue
        values = {}
        for col, (pid, conv) in enumerate(converters, start=1):
            v = str(r[col]).strip()
            if v:
                values[pid] = conv(v)
        out_rows.append({"title": str(r[0]).strip() if width else "", "properties": values})
    return {"properties": props}, out_rows


def _read_table(name: str, data: bytes) -> tuple[list[str], list[list[str]]]:
    if name.endswith(".csv"):
        for enc in ("utf-8-sig", "gb18030"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise HTTPException(400, "无法识别 CSV 文件编码")
        rows = list(csv.reader(io.StringIO(text)))
    else:
        from openpyxl import load_workbook

        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:  # noqa: BLE001
            raise HTTPException(400, "无法读取 Excel 文件") from None
        ws = wb.worksheets[0]
        rows = []
        for r in ws.iter_rows(values_only=True):
            line = []
            for c in r:
                if isinstance(c, datetime):
                    line.append(c.strftime("%Y-%m-%d %H:%M") if (c.hour or c.minute) else c.strftime("%Y-%m-%d"))
                elif isinstance(c, float) and c.is_integer():
                    line.append(str(int(c)))
                elif isinstance(c, bool):
                    line.append("是" if c else "否")
                else:
                    line.append("" if c is None else str(c))
            rows.append(line)
    if not rows:
        raise HTTPException(400, "表格是空的")
    return rows[0], rows[1:]


@router.post("/import", response_model=PageOut, status_code=201)
async def import_file(
    file: UploadFile = File(...),
    parent_id: uuid.UUID | None = Form(default=None),
    private: bool = Form(default=False),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    """导入 Markdown / HTML / Word / 纯文本为文档，导入 CSV / Excel 为数据库。"""
    data = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"文件不能超过 {get_settings().max_upload_mb} MB")
    if parent_id is not None:
        parent = await pagesvc.live_page(session, parent_id)
        if parent.kind != "doc":
            raise HTTPException(400, "只能导入到普通页面下")
        await require(session, user, parent_id, "edit")
    name = (file.filename or "导入").strip()
    lower = name.lower()
    title = re.sub(r"\.[^.]+$", "", name)[:500]

    if lower.endswith((".csv", ".xlsx", ".xlsm")):
        header, rows = _read_table(lower, data)
        if len(rows) > 5000:
            raise HTTPException(400, "单次最多导入 5000 行")
        schema, row_specs = infer_table(header, rows)
        page = await pagesvc.new_database(
            session, user, parent_id=parent_id, title=title, private=private, schema=schema,
            views=[{"name": "表格", "type": "table", "config": {}}], rows=row_specs,
        )
    else:
        if lower.endswith((".md", ".markdown")):
            nodes = markdown_to_json(data.decode("utf-8", errors="replace"))
        elif lower.endswith((".html", ".htm")):
            html = data.decode("utf-8", errors="replace")
            m = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
            if m and m.group(1).strip():
                title = m.group(1).strip()[:500]
            nodes = html_to_json(html)
        elif lower.endswith(".docx"):
            try:
                nodes = docx_to_json(data)
            except Exception:  # noqa: BLE001
                raise HTTPException(400, "无法读取 Word 文件（仅支持 .docx）") from None
        elif lower.endswith(".txt"):
            nodes = text_to_json(data.decode("utf-8", errors="replace"))
        else:
            raise HTTPException(400, "不支持的文件类型。支持：.md .html .docx .txt .csv .xlsx")
        # Markdown / HTML 的第一个一级标题作为页面标题
        if nodes and nodes[0].get("type") == "heading" and (nodes[0].get("attrs") or {}).get("level") == 1:
            heading = "".join(c.get("text", "") for c in nodes[0].get("content") or []).strip()
            if heading:
                title = heading[:500]
                nodes = nodes[1:]
        page = await pagesvc.new_page(session, user, parent_id=parent_id, title=title, private=private)
        await _store_inline_images(session, user, page.id, nodes)
        await links.resolve_wikilinks(session, await Resolver.load(session, await subject_for(session, user)), nodes)
        from ..content import json_to_doc
        from ..models import PageContent
        from ..ydoc_utils import extract_text

        content = await session.get(PageContent, page.id)
        doc = json_to_doc(nodes)
        content.ydoc = doc.get_update()
        content.text = extract_text(doc)
        await links.sync_doc(session, page.id, doc)
    await session.commit()
    await session.refresh(page)
    return pagesvc.page_out(page, await Resolver.load(session, await subject_for(session, user)))


# ------------------------------------------------------------------ 导出


async def _load_images(session: AsyncSession, nodes: list[dict]) -> dict[str, tuple[str, bytes]]:
    """读取内容中引用的站内图片，用于嵌入导出文件。"""
    srcs = set()

    def walk(items):
        for n in items:
            if n.get("type") == "image":
                srcs.add((n.get("attrs") or {}).get("src", ""))
            if n.get("content"):
                walk(n["content"])

    walk(nodes)
    out = {}
    storage = get_storage()
    for src in srcs:
        m = _FILE_SRC.match(src or "")
        if not m:
            continue
        record = await session.get(FileModel, uuid.UUID(m.group(1)))
        if record is None or not record.mime.startswith("image/") or not await storage.exists(record.storage_key):
            continue
        key = record.storage_key
        out[src] = (record.mime, await run_in_threadpool(lambda k=key: b"".join(storage.open(k))))
    return out


@router.get("/pages/{page_id}/export")
async def export_page(
    page_id: uuid.UUID,
    request: Request,
    format: str = Query("md", pattern="^(md|html|docx)$"),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    page = await pagesvc.live_page(session, page_id)
    await require(session, user, page_id, "view")
    audit.record(session, "page.export", user=user, request=request, target_type="page", target_id=page_id,
                 target_title=page.title, detail={"format": format})
    await session.commit()
    state = await pagesvc.latest_state(session, page_id)
    nodes = doc_to_json(doc_from_state(state))
    title = page.title or "未命名"
    if format == "md":
        body = (f"# {title}\n\n" + json_to_markdown(nodes)).encode()
        mime = "text/markdown; charset=utf-8"
    elif format == "html":
        images = await _load_images(session, nodes)
        html = json_to_html(nodes, lambda src: data_uri(*images[src]) if src in images else None)
        body = html_document(title, html).encode()
        mime = "text/html; charset=utf-8"
    else:
        images = await _load_images(session, nodes)
        body = json_to_docx(title, nodes, lambda src: images[src][1] if src in images else None)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return Response(body, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(title)}.{format}"})
