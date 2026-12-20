"""Markdown 库导入导出（第五阶段）。

导出的 zip 是一个普通的 Markdown 文件夹，常见的本地 Markdown 笔记软件可以直接打开：
  * 有子页面的页面导出为同名文件夹，页面本身是文件夹里的同名 .md（「文件夹笔记」）；
  * 页面链接导出为 [[笔记名]]，指向导出范围以外的页面时导出为指回位面的普通链接；
  * #标签、数学公式（$…$ / $$…$$）原样保留；
  * 图片和附件放进 attachments/ 目录，用相对路径引用；
  * 标题、创建 / 更新时间、标签写在文件开头的 YAML 属性区；数据库记录的字段也写在这里，
    数据库另外导出一份 CSV。

导入时按相反的规则把文件夹结构还原为页面层级，并解析 [[链接]]、![[嵌入]]、相对路径图片与 #标签。
"""

import csv
import io
import json
import mimetypes
import posixpath
import re
import tempfile
import uuid
import zipfile
from datetime import datetime
from typing import BinaryIO
from urllib.parse import quote, unquote

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from . import jobs, links, pagesvc
from .config import get_settings
from .content import doc_to_json, json_to_doc, json_to_markdown, markdown_to_json
from .models import File as FileModel
from .models import Page, PageContent, PageTag, User
from .permissions import Resolver, at_least, subject_for
from .storage import get_storage
from .ydoc_utils import doc_from_state, extract_text, normalize_tag

MAX_PAGES = 3000
MAX_MEMBERS = 10000
MAX_TOTAL_BYTES = 4 * 1024**3
_INVALID = re.compile(r'[\\/:*?"<>|\x00-\x1f#^\[\]]')
_FILE_SRC = re.compile(r"^/api/files/([0-9a-fA-F-]{36})")


def safe_name(title: str | None) -> str:
    """把页面标题变为合法的文件名（去掉文件系统和 [[链接]] 中有特殊含义的字符）。"""
    s = _INVALID.sub(" ", title or "")
    s = re.sub(r"\s+", " ", s).strip().strip(".")
    return s[:100]


def _yaml_value(v) -> str:
    if isinstance(v, list):
        return "[" + ", ".join(json.dumps(x, ensure_ascii=False) for x in v) + "]"
    return json.dumps(v, ensure_ascii=False)


_PLAIN_KEY = re.compile(r"[\w\u4e00-\u9fff-]+")


def _frontmatter(fields: dict) -> str:
    lines = []
    for k, v in fields.items():
        if v in (None, "", []):
            continue
        key = k if _PLAIN_KEY.fullmatch(k) else json.dumps(k, ensure_ascii=False)
        lines.append(f"{key}: {_yaml_value(v)}")
    return "---\n" + "\n".join(lines) + "\n---\n\n" if lines else ""


# ================================================================ 导出


async def export_vault(session: AsyncSession, resolver: Resolver, root: Page) -> tuple[BinaryIO, int]:
    from .routers.databases import _rows, table_matrix  # 避免循环导入

    ids = [root.id] + list(await pagesvc.descendant_ids(session, root.id))
    pages = {p.id: p for p in (await session.execute(
        select(Page).where(Page.id.in_(ids), Page.deleted_at.is_(None))
    )).scalars() if at_least(resolver.level(p.id), "view")}
    if len(pages) > MAX_PAGES:
        raise HTTPException(400, f"一次最多导出 {MAX_PAGES} 个页面，请选择范围更小的页面")

    # 无权查看的中间页面被跳过时，其子页面挂到最近的可见祖先下
    def export_parent(p: Page) -> uuid.UUID | None:
        cur = p.parent_id
        while cur is not None and cur not in pages:
            parent = resolver.parent.get(cur)
            cur = parent
        return cur if p.id != root.id else None

    children: dict[uuid.UUID | None, list[Page]] = {}
    for p in pages.values():
        children.setdefault(export_parent(p), []).append(p)
    for v in children.values():
        v.sort(key=lambda x: (x.position, x.created_at))

    used: dict[str, set[str]] = {}
    note_path: dict[uuid.UUID, str] = {}

    def unique(folder: str, name: str) -> str:
        taken = used.setdefault(folder, set())
        base, n = name, 2
        while name.lower() in taken:
            name = f"{base} ({n})"
            n += 1
        taken.add(name.lower())
        return name

    def assign(p: Page, folder: str) -> None:
        name = unique(folder, safe_name(p.title) or "无标题")
        kids = children.get(p.id, [])
        if kids or p.id == root.id or p.kind == "database":
            sub = posixpath.join(folder, name)
            note_path[p.id] = posixpath.join(sub, name + ".md")
            used.setdefault(sub, set()).add(name.lower())
            for k in kids:
                assign(k, sub)
        else:
            note_path[p.id] = posixpath.join(folder, name + ".md")

    assign(root, "")
    base_counts: dict[str, int] = {}
    for path in note_path.values():
        b = posixpath.basename(path)[:-3].lower()
        base_counts[b] = base_counts.get(b, 0) + 1
    wiki = {str(pid): (posixpath.basename(path)[:-3] if base_counts[posixpath.basename(path)[:-3].lower()] == 1 else path[:-3])
            for pid, path in note_path.items()}

    tags: dict[uuid.UUID, list[str]] = {}
    for pid, tag in (await session.execute(select(PageTag.page_id, PageTag.tag).where(PageTag.page_id.in_(pages)))).all():
        tags.setdefault(pid, []).append(tag)
    users = {str(u.id): u.name for u in (await session.execute(select(User))).scalars()}
    settings = get_settings()
    storage = get_storage()
    root_dir = note_path[root.id].split("/")[0]
    attachments: dict[uuid.UUID, str] = {}
    att_used: set[str] = set()

    spool = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
    zf = zipfile.ZipFile(spool, "w", zipfile.ZIP_DEFLATED)

    async def attachment(file_id: uuid.UUID) -> str | None:
        if file_id in attachments:
            return attachments[file_id]
        record = await session.get(FileModel, file_id)
        if record is None or record.page_id not in pages or not await storage.exists(record.storage_key):
            return None
        name = safe_name(record.name) or "附件"
        stem, ext = posixpath.splitext(name)
        n = 2
        while name.lower() in att_used:
            name = f"{stem} ({n}){ext}"
            n += 1
        att_used.add(name.lower())
        path = posixpath.join(root_dir, "attachments", name)

        def copy(key=record.storage_key, target=path) -> None:
            with zf.open(target, "w") as out:
                for chunk in storage.open(key):
                    out.write(chunk)

        await run_in_threadpool(copy)
        attachments[file_id] = path
        return path

    async def rewrite_files(nodes: list[dict], note_dir: str) -> None:
        for n in nodes:
            attrs = n.get("attrs") or {}
            if n.get("type") == "image":
                m = _FILE_SRC.match(attrs.get("src") or "")
                if m and (path := await attachment(uuid.UUID(m.group(1)))):
                    attrs["src"] = quote(posixpath.relpath(path, note_dir))
            for mark in n.get("marks") or []:
                if mark.get("type") == "link":
                    m = _FILE_SRC.match((mark.get("attrs") or {}).get("href") or "")
                    if m and (path := await attachment(uuid.UUID(m.group(1)))):
                        mark["attrs"]["href"] = quote(posixpath.relpath(path, note_dir))
            if n.get("content"):
                await rewrite_files(n["content"], note_dir)

    def fmt_time(t: datetime) -> str:
        return t.astimezone().strftime("%Y-%m-%dT%H:%M:%S")

    for pid, path in note_path.items():
        p = pages[pid]
        nodes = doc_to_json(doc_from_state(await pagesvc.latest_state(session, pid)))
        await rewrite_files(nodes, posixpath.dirname(path))
        fields: dict = {"title": p.title or "无标题", "created": fmt_time(p.created_at), "updated": fmt_time(p.updated_at),
                        "tags": sorted(tags.get(pid, [])), "weimian": f"{settings.public_url.rstrip('/')}/p/{pid}" if settings.public_url else str(pid)}
        extra = ""
        if p.kind == "row" and p.parent_id in pages and pages[p.parent_id].db_schema:
            header, data = table_matrix(pages[p.parent_id].db_schema, [p], users, {})
            for k, v in zip(header[1:], data[0][1:]):
                fields.setdefault(k, v)
        if p.kind == "database":
            records = [r for r in await _rows(session, p.id) if r.id in pages]
            header, data = table_matrix(p.db_schema or {}, records, users, {})
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(header)
            writer.writerows(data)
            zf.writestr(path[:-3] + ".csv", "\ufeff" + buf.getvalue())
            cols = header[:6]
            table = ["| " + " | ".join(c.replace("|", "\\|") for c in cols) + " |", "|" + "---|" * len(cols)]
            for r, line in zip(records, data):
                cells = [f"[[{wiki.get(str(r.id), safe_name(r.title))}]]"] + [v.replace("|", "\\|").replace("\n", " ") for v in line[1:6]]
                table.append("| " + " | ".join(cells) + " |")
            extra = "\n## 记录\n\n" + "\n".join(table) + "\n"
        body = json_to_markdown(nodes, wiki=wiki, link_base=settings.public_url)
        zf.writestr(path, _frontmatter(fields) + (body if body.strip() else "") + extra)

    zf.close()
    spool.seek(0)
    return spool, len(note_path)


# ================================================================ 导入

_EMBED = re.compile(r"!\[\[([^\]|#\n]+)(?:#[^\]|\n]*)?(?:\|[^\]\n]*)?\]\]")
_MD_LINK = re.compile(r"(!?)\[([^\]\n]*)\]\((?:<([^>\n]+)>|([^)\s]+))(?:\s+\"[^\"]*\")?\)")
_FM = re.compile(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", re.S)
_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}


def _split_frontmatter(text: str) -> tuple[dict, str]:
    m = _FM.match(text)
    if not m:
        return {}, text
    import yaml

    try:
        data = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return {}, text
    return (data if isinstance(data, dict) else {}), text[m.end():]


def _fm_tags(fm: dict) -> list[str]:
    raw = fm.get("tags", fm.get("tag"))
    if isinstance(raw, str):
        raw = re.split(r"[,\s]+", raw)
    if not isinstance(raw, list):
        return []
    return [t for t in (normalize_tag(str(x)) for x in raw) if t]


def _clean_member(name: str) -> str | None:
    name = name.replace("\\", "/")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or any(p.startswith(".") or p == "__MACOSX" for p in parts):
        return None
    return "/".join(parts)


async def import_vault(session: AsyncSession, user: User, fileobj: BinaryIO, *, title: str,
                       parent_id: uuid.UUID | None, private: bool) -> Page:
    try:
        zf = zipfile.ZipFile(fileobj)
    except zipfile.BadZipFile:
        raise HTTPException(400, "不是有效的 zip 文件") from None
    settings = get_settings()
    limit = settings.max_upload_mb * 1024 * 1024
    members: dict[str, zipfile.ZipInfo] = {}
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = _clean_member(info.filename)
        if name is None:
            continue
        members[name] = info
        total += info.file_size
    if len(members) > MAX_MEMBERS or total > MAX_TOTAL_BYTES:
        raise HTTPException(400, "压缩包中的文件过多或解压后过大")
    # zip 里只有一个顶层文件夹时（打包整个文件夹的常见做法），去掉这一层
    tops = {n.split("/")[0] for n in members}
    top_name = ""
    if len(tops) == 1 and all("/" in n for n in members):
        top_name = tops.pop()
        members = {n[len(top_name) + 1:]: i for n, i in members.items()}
    notes = sorted(n for n in members if n.lower().endswith((".md", ".markdown")))
    if not notes:
        raise HTTPException(400, "压缩包中没有 Markdown 文件")
    if len(notes) > MAX_PAGES:
        raise HTTPException(400, f"一次最多导入 {MAX_PAGES} 篇笔记")
    assets = {n: i for n, i in members.items() if n not in notes and not n.lower().endswith(".canvas")}

    def stem(path: str) -> str:
        return re.sub(r"\.(md|markdown)$", "", posixpath.basename(path), flags=re.I)

    folders: set[str] = set()
    for n in notes:
        d = posixpath.dirname(n)
        while d:
            folders.add(d)
            d = posixpath.dirname(d)

    # 文件夹笔记：「A/A.md」或与文件夹同级的「A.md」作为文件夹本身的页面
    folder_note: dict[str, str] = {}
    for f in folders:
        for cand in (f"{f}/{posixpath.basename(f)}.md", f"{f}.md"):
            if cand in notes:
                folder_note[f] = cand
                break
    if top_name and f"{top_name}.md" in notes and top_name not in folders:
        folder_note[""] = f"{top_name}.md"  # 「库/库.md」是整个库的文件夹笔记
    note_folder = {v: k for k, v in folder_note.items()}

    root = await pagesvc.new_page(session, user, parent_id=parent_id, title=title, icon="🗂️", private=private)
    folder_page: dict[str, Page] = {"": root}
    for f in sorted(folders, key=lambda x: (x.count("/"), x.lower())):
        folder_page[f] = await pagesvc.new_page(session, user, parent_id=folder_page[posixpath.dirname(f)].id,
                                                title=posixpath.basename(f)[:500])
    note_page: dict[str, Page] = {}
    for n in sorted(notes, key=str.lower):
        if n in note_folder:
            note_page[n] = folder_page[note_folder[n]]
            continue
        note_page[n] = await pagesvc.new_page(session, user, parent_id=folder_page[posixpath.dirname(n)].id, title=stem(n)[:500])

    by_path = {n[: n.rfind(".")].lower(): p for n, p in note_page.items()}
    by_name: dict[str, Page] = {}
    for n in notes:
        by_name.setdefault(stem(n).lower(), note_page[n])
    for f, p in folder_page.items():
        if f:
            by_path.setdefault(f.lower(), p)
            by_name.setdefault(posixpath.basename(f).lower(), p)
    asset_by_name: dict[str, str] = {}
    for a in assets:
        asset_by_name.setdefault(posixpath.basename(a).lower(), a)

    storage = get_storage()
    uploaded: dict[str, FileModel] = {}

    async def upload(path: str, page: Page) -> FileModel | None:
        if path in uploaded:
            return uploaded[path]
        info = assets.get(path)
        if info is None or info.file_size > limit:
            return None
        data = await run_in_threadpool(zf.read, info)
        file_id = uuid.uuid4()
        key = f"{file_id.hex[:2]}/{file_id.hex}"
        mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
        await storage.put(key, io.BytesIO(data), len(data), mime)
        record = FileModel(id=file_id, name=posixpath.basename(path)[:500], mime=mime, size=len(data), storage_key=key,
                           page_id=page.id, uploaded_by=user.id)
        session.add(record)
        jobs.enqueue(session, "file.process", {"file_id": str(file_id)})
        uploaded[path] = record
        return record

    def find_asset(target: str, note_dir: str) -> str | None:
        target = unquote(target).strip()
        rel = posixpath.normpath(posixpath.join(note_dir, target))
        if rel in assets:
            return rel
        if target in assets:
            return target
        return asset_by_name.get(posixpath.basename(target).lower())

    def find_note(target: str, note_dir: str) -> Page | None:
        target = re.sub(r"\.(md|markdown)$", "", unquote(target).strip(), flags=re.I)
        rel = posixpath.normpath(posixpath.join(note_dir, target)).lower()
        return by_path.get(rel) or by_path.get(target.lower()) or by_name.get(posixpath.basename(target).lower())

    def file_md(record: FileModel, alt: str = "") -> str:
        if record.mime.startswith("image/"):
            return f"![{alt or record.name}](/api/files/{record.id})"
        return f"[📎 {alt or record.name}](/api/files/{record.id})"

    resolver = await Resolver.load(session, await subject_for(session, user))

    for n in notes:
        page = note_page[n]
        note_dir = posixpath.dirname(n)
        text = (await run_in_threadpool(zf.read, members[n])).decode("utf-8-sig", errors="replace")
        fm, body = _split_frontmatter(text)

        # ![[图片.png]] / ![[笔记]]
        async def sub_embeds(src: str) -> str:
            out, pos = [], 0
            for m in _EMBED.finditer(src):
                out.append(src[pos:m.start()])
                target = m.group(1).strip()
                asset = find_asset(target, note_dir)
                record = await upload(asset, page) if asset else None
                if record is not None:
                    out.append(file_md(record))
                elif find_note(target, note_dir) is not None:
                    out.append(f"[[{target}]]")
                else:
                    out.append(m.group(0))
                pos = m.end()
            out.append(src[pos:])
            return "".join(out)

        # 相对路径的 ![图](a.png) / [附件](a.pdf) / [笔记](b.md)
        async def sub_links(src: str) -> str:
            out, pos = [], 0
            for m in _MD_LINK.finditer(src):
                out.append(src[pos:m.start()])
                bang, label, url = m.group(1), m.group(2), (m.group(3) or m.group(4) or "")
                replaced = None
                if not re.match(r"^([a-z][\w+.-]*:|/|#)", url, re.I):
                    path = url.split("#")[0]
                    asset = find_asset(path, note_dir)
                    if asset:
                        record = await upload(asset, page)
                        if record is not None:
                            replaced = file_md(record, label)
                    elif path.lower().endswith((".md", ".markdown")) and (target := find_note(path, note_dir)) is not None:
                        replaced = f"[{label}](/p/{target.id})" if label else f"[{target.title}](/p/{target.id})"
                out.append(replaced if replaced is not None else m.group(0))
                pos = m.end()
            out.append(src[pos:])
            return "".join(out)

        body = await sub_links(await sub_embeds(body))
        nodes = markdown_to_json(body)
        if nodes and nodes[0].get("type") == "heading" and (nodes[0].get("attrs") or {}).get("level") == 1:
            heading = "".join(c.get("text", "") for c in nodes[0].get("content") or []).strip()
            if heading == page.title:
                nodes = nodes[1:]

        def resolve(items: list[dict]) -> None:
            for x in items:
                if x.get("type") == "pageLink" and not (x.get("attrs") or {}).get("id"):
                    target = find_note(x["attrs"].get("title") or "", note_dir)
                    if target is not None:
                        x["attrs"]["id"] = str(target.id)
                        x["attrs"]["title"] = target.title
                if x.get("content"):
                    resolve(x["content"])

        resolve(nodes)
        await links.resolve_wikilinks(session, resolver, nodes)  # 库外的 [[标题]]：匹配系统中已有的同名页面
        tag_list = _fm_tags(fm)
        if tag_list:
            line: list[dict] = []
            for t in tag_list:
                line += [{"type": "tag", "attrs": {"name": t}}, {"type": "text", "text": " "}]
            nodes = [{"type": "paragraph", "content": line[:-1]}] + nodes

        doc = json_to_doc(nodes)
        content = await session.get(PageContent, page.id)
        content.ydoc = doc.get_update()
        content.text = extract_text(doc)
        await links.sync_doc(session, page.id, doc)

    # 没有被任何笔记引用的附件挂到根页面，避免丢失
    for path in assets:
        if path not in uploaded:
            await upload(path, root)
    return root
