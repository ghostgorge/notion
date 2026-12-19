"""附件解析（在 worker 容器中运行）。

  文本 / Markdown / CSV / JSON   直接读取
  PDF                           pypdf 提取文字；扫描版（几乎没有文字）用 pdftoppm 转图片后 OCR
  Word / Excel / PowerPoint     python-docx / openpyxl / python-pptx
  图片                          生成缩略图 + Tesseract OCR（中英文）
  音频 / 视频                   ffmpeg 转码为 16kHz 单声道后调用 OpenAI 兼容的语音转写接口；视频另截取封面

解析出的文字用于全文搜索、插入页面以及第四阶段的语义检索。
"""

import asyncio
import io
import json
import logging
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import File
from .storage import get_storage

log = logging.getLogger("weimian.fileproc")

THUMB_SIZE = 480
TEXT_MIMES = {"application/json", "application/xml", "application/x-yaml", "application/csv"}
TEXT_EXTS = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".log", ".ini", ".html", ".htm"}
DOCX = {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
XLSX = {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
PPTX = {"application/vnd.openxmlformats-officedocument.presentationml.presentation"}


class Skip(Exception):
    """该类型不需要（或当前配置下无法）解析。"""


def kind_of(mime: str, name: str) -> str:
    ext = Path(name).suffix.lower()
    if mime.startswith("image/") and mime != "image/svg+xml":
        return "image"
    if mime == "application/pdf" or ext == ".pdf":
        return "pdf"
    if mime in DOCX or ext == ".docx":
        return "docx"
    if mime in XLSX or ext == ".xlsx":
        return "xlsx"
    if mime in PPTX or ext == ".pptx":
        return "pptx"
    if mime.startswith("audio/"):
        return "audio"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("text/") or mime in TEXT_MIMES or ext in TEXT_EXTS:
        return "text"
    return "other"


def _run(cmd: list[str], timeout: float = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout, check=True)


def has_tool(name: str) -> bool:
    return shutil.which(name) is not None


# ------------------------------------------------------------------ 各类型解析（同步，在线程中执行）


def decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def ocr_image(path: Path) -> str:
    s = get_settings()
    if not s.ocr_enabled or not has_tool("tesseract"):
        return ""
    out = _run(["tesseract", str(path), "stdout", "-l", s.ocr_languages, "--psm", "3"], timeout=300)
    return _tidy_ocr(out.stdout.decode("utf-8", errors="replace"))


def _tidy_ocr(text: str) -> str:
    """Tesseract 识别中文时会在汉字之间插入空格，这里去掉。"""
    import re

    text = re.sub(r"(?<=[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]) +(?=[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef])", "", text)
    lines = [ln.rstrip() for ln in text.splitlines()]
    out, blank = [], False
    for ln in lines:
        if not ln.strip():
            if not blank and out:
                out.append("")
            blank = True
            continue
        out.append(ln)
        blank = False
    return "\n".join(out).strip()


def image_thumbnail(path: Path) -> tuple[bytes, dict]:
    from PIL import Image, ImageOps

    with Image.open(path) as im:
        meta = {"width": im.width, "height": im.height}
        im = ImageOps.exif_transpose(im)
        im.thumbnail((THUMB_SIZE, THUMB_SIZE))
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            im = bg
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
    return buf.getvalue(), meta


def extract_pdf(path: Path, workdir: Path) -> tuple[str, str, dict, bytes | None]:
    from pypdf import PdfReader

    s = get_settings()
    reader = PdfReader(str(path))
    pages = len(reader.pages)
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001  个别页面解析失败不影响其他页面
            parts.append("")
    text = "\n\n".join(p.strip() for p in parts if p.strip())
    source = "pdf"
    thumb = None
    if has_tool("pdftoppm"):
        try:
            _run(["pdftoppm", "-f", "1", "-l", "1", "-singlefile", "-scale-to", str(THUMB_SIZE), "-jpeg", str(path), str(workdir / "thumb")], timeout=120)
            thumb = (workdir / "thumb.jpg").read_bytes()
        except (subprocess.SubprocessError, OSError):
            thumb = None
    # 平均每页不到 30 个字符，视为扫描版
    if len(text.replace(" ", "")) < 30 * max(pages, 1) and s.ocr_enabled and has_tool("pdftoppm") and has_tool("tesseract"):
        last = min(pages, s.ocr_max_pages)
        _run(["pdftoppm", "-f", "1", "-l", str(last), "-r", "200", "-png", str(path), str(workdir / "p")], timeout=900)
        ocr_parts = [ocr_image(img) for img in sorted(workdir.glob("p*.png"))]
        ocr_text = "\n\n".join(p for p in ocr_parts if p)
        if len(ocr_text) > len(text):
            text, source = ocr_text, "ocr"
    return text, source, {"pages": pages}, thumb


def extract_docx(path: Path) -> str:
    import docx

    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def extract_xlsx(path: Path) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        parts.append(f"# {ws.title}")
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in row]
            if any(c.strip() for c in cells):
                parts.append("\t".join(cells).rstrip())
    wb.close()
    return "\n".join(parts)


def extract_pptx(path: Path) -> tuple[str, dict]:
    from pptx import Presentation

    prs = Presentation(str(path))
    parts = []
    for i, slide in enumerate(prs.slides, 1):
        texts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    texts.append(t)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    texts.append(" | ".join(c.text.strip() for c in row.cells))
        if slide.has_notes_slide:
            note = slide.notes_slide.notes_text_frame.text.strip()
            if note:
                texts.append(f"备注：{note}")
        if texts:
            parts.append(f"# 第 {i} 页\n" + "\n".join(texts))
    return "\n\n".join(parts), {"slides": len(prs.slides)}


def media_info(path: Path) -> dict:
    if not has_tool("ffprobe"):
        return {}
    try:
        out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)], timeout=60)
        duration = float(json.loads(out.stdout).get("format", {}).get("duration", 0))
        return {"duration": round(duration, 1)} if duration else {}
    except (subprocess.SubprocessError, ValueError, OSError):
        return {}


def video_thumbnail(path: Path, workdir: Path, duration: float) -> bytes | None:
    if not has_tool("ffmpeg"):
        return None
    out = workdir / "cover.jpg"
    at = "1" if duration > 2 else "0"
    try:
        _run(["ffmpeg", "-y", "-loglevel", "error", "-ss", at, "-i", str(path), "-frames:v", "1",
              "-vf", f"scale='min({THUMB_SIZE},iw)':-2", str(out)], timeout=120)
        return out.read_bytes() if out.exists() else None
    except (subprocess.SubprocessError, OSError):
        return None


def to_speech_audio(path: Path, workdir: Path) -> Path:
    """转成 16kHz 单声道 MP3（体积小，语音识别效果不受影响）。"""
    out = workdir / "speech.mp3"
    _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
          "-c:a", "libmp3lame", "-b:a", "32k", str(out)], timeout=1800)
    return out


# 测试中替换为 httpx.MockTransport
asr_transport: httpx.AsyncBaseTransport | None = None


async def transcribe(audio: Path) -> str:
    s = get_settings()
    base = (s.asr_base_url or s.ai_base_url).rstrip("/")
    headers = {}
    key = s.asr_api_key or s.ai_api_key
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = {"model": s.asr_model, "response_format": "json"}
    if s.asr_language:
        data["language"] = s.asr_language
    async with httpx.AsyncClient(timeout=s.asr_timeout, transport=asr_transport) as client:
        with audio.open("rb") as fh:
            resp = await client.post(f"{base}/audio/transcriptions", headers=headers, data=data,
                                     files={"file": (audio.name, fh, "audio/mpeg")})
        resp.raise_for_status()
        if resp.headers.get("content-type", "").startswith("application/json"):
            return str(resp.json().get("text", "")).strip()
        return resp.text.strip()


# ------------------------------------------------------------------ 入口


async def _download(key: str, dest: Path) -> None:
    storage = get_storage()

    def _write() -> None:
        with dest.open("wb") as fh:
            for chunk in storage.open(key):
                fh.write(chunk)

    await asyncio.to_thread(_write)


async def _put_thumb(record: File, data: bytes) -> str:
    key = f"{record.storage_key}.thumb.jpg"
    await get_storage().put(key, io.BytesIO(data), len(data), "image/jpeg")
    return key


async def process(session: AsyncSession, record: File) -> None:
    """解析一个附件并把结果写回 files 表（调用方负责提交事务）。"""
    s = get_settings()
    kind = kind_of(record.mime, record.name)
    record.status = "processing"
    record.error = None
    await session.commit()

    text, source, meta, thumb = "", None, {"kind": kind}, None
    with tempfile.TemporaryDirectory(prefix="wm-file-") as tmp:
        workdir = Path(tmp)
        src = workdir / ("src" + (Path(record.name).suffix.lower()[:10] or ""))
        try:
            if kind == "other":
                raise Skip("该文件类型不需要解析")
            await _download(record.storage_key, src)
            if kind == "text":
                text, source = decode_text(src.read_bytes()), "text"
            elif kind == "image":
                from PIL import UnidentifiedImageError

                try:
                    thumb, info = await asyncio.to_thread(image_thumbnail, src)
                except UnidentifiedImageError as exc:
                    raise Skip("无法识别的图片格式") from exc
                meta.update(info)
                text, source = await asyncio.to_thread(ocr_image, src), "ocr"
            elif kind == "pdf":
                text, source, info, thumb = await asyncio.to_thread(extract_pdf, src, workdir)
                meta.update(info)
            elif kind == "docx":
                text, source = await asyncio.to_thread(extract_docx, src), "office"
            elif kind == "xlsx":
                text, source = await asyncio.to_thread(extract_xlsx, src), "office"
            elif kind == "pptx":
                text, info = await asyncio.to_thread(extract_pptx, src)
                source = "office"
                meta.update(info)
            elif kind in ("audio", "video"):
                meta.update(await asyncio.to_thread(media_info, src))
                if kind == "video":
                    thumb = await asyncio.to_thread(video_thumbnail, src, workdir, meta.get("duration", 0))
                if s.asr_enabled and has_tool("ffmpeg"):
                    audio = await asyncio.to_thread(to_speech_audio, src, workdir)
                    text, source = await transcribe(audio), "asr"
                elif not thumb:
                    raise Skip("未启用语音转文字（ASR_ENABLED）")
        except Skip as exc:
            record.status = "skipped"
            record.error = str(exc)
        else:
            record.status = "done"
        if thumb:
            record.thumbnail_key = await _put_thumb(record, thumb)
    if text:
        record.extracted_text = text[: s.extract_max_chars]
        record.text_source = source
    record.meta = {**(record.meta or {}), **meta}
    record.processed_at = datetime.now(UTC)
