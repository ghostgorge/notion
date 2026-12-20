"""文档内容转换。

编辑器（TipTap + Yjs）的文档在服务端以 Yjs XmlFragment 保存。这里用一棵与 ProseMirror JSON
相同结构的树作为中间格式：

    {"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "标题", "marks": [...]}]}

围绕这棵树提供：
    Yjs 文档 ⇄ JSON        doc_to_json / write_json
    HTML / Markdown / Word → JSON（导入、模板、开放接口）
    JSON → HTML / Markdown / Word（导出）
"""

import base64
import contextvars
import html as htmllib
import io
import re
from html.parser import HTMLParser
from typing import Any

from pycrdt import Doc, XmlElement, XmlFragment, XmlText

from .ydoc_utils import FRAGMENT_NAME

Node = dict[str, Any]

# ProseMirror 结构约束
_BLOCK_CONTAINERS = {"blockquote", "listItem", "taskItem", "tableCell", "tableHeader"}
_LISTS = {"bulletList": "listItem", "orderedList": "listItem", "taskList": "taskItem"}
_MARK_ORDER = ["link", "bold", "italic", "underline", "strike", "code", "highlight"]
# 内联节点：文字、换行，以及第五阶段的页面链接 [[ ]]、#标签、行内公式
_ATOMS = {"pageLink", "tag", "mathInline"}
INLINE_TYPES = {"text", "hardBreak"} | _ATOMS
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


# ============================================================ Yjs ⇄ JSON


def _fragment(doc: Doc) -> XmlFragment:
    return doc.get(FRAGMENT_NAME, type=XmlFragment)


def _clean_attrs(attrs: dict) -> dict:
    out = {}
    for k, v in attrs.items():
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        out[k] = v
    return out


def _xml_to_nodes(parent) -> list[Node]:
    nodes: list[Node] = []
    for child in parent.children:
        if isinstance(child, XmlText):
            for chunk, fmt in child.diff():
                if not isinstance(chunk, str) or not chunk:
                    continue
                node: Node = {"type": "text", "text": chunk}
                if fmt:
                    node["marks"] = [
                        {"type": k, **({"attrs": dict(v)} if isinstance(v, dict) and v else {})} for k, v in fmt.items()
                    ]
                nodes.append(node)
        elif isinstance(child, XmlElement):
            node = {"type": child.tag}
            attrs = _clean_attrs(dict(child.attributes))
            if attrs:
                node["attrs"] = attrs
            content = _xml_to_nodes(child)
            if content:
                node["content"] = content
            nodes.append(node)
    return nodes


def doc_to_json(doc: Doc) -> list[Node]:
    return _xml_to_nodes(_fragment(doc))


def _inline_runs(nodes: list[Node]) -> list[tuple[str, dict | None]]:
    runs = []
    for n in nodes:
        if n.get("type") == "text" and n.get("text"):
            fmt = {m["type"]: m.get("attrs", {}) for m in n.get("marks", [])} or None
            runs.append((n["text"], fmt))
    return runs


def _fill(el: XmlElement, node: Node) -> None:
    content = node.get("content") or []
    if not content:
        return
    if any(c.get("type") == "text" for c in content):
        buf: list[Node] = []

        def flush() -> None:
            if buf:
                text = el.children.append(XmlText())
                offset = 0
                for chunk, fmt in _inline_runs(buf):
                    text.insert(offset, chunk, fmt)
                    offset += len(chunk.encode())
                buf.clear()

        for c in content:
            if c.get("type") == "text":
                buf.append(c)
            else:
                flush()
                child = el.children.append(XmlElement(c["type"], {k: v for k, v in (c.get("attrs") or {}).items() if v is not None}))
                _fill(child, c)
        flush()
    else:
        for c in content:
            child = el.children.append(XmlElement(c["type"], {k: v for k, v in (c.get("attrs") or {}).items() if v is not None}))
            _fill(child, c)


def write_json(doc: Doc, nodes: list[Node], replace: bool = True) -> None:
    """把 JSON 内容写入 Yjs 文档（默认替换全部内容）。"""
    frag = _fragment(doc)
    nodes = normalize(nodes)
    with doc.transaction():
        if replace:
            while len(frag.children):
                del frag.children[0]
        for n in nodes:
            el = frag.children.append(XmlElement(n["type"], {k: v for k, v in (n.get("attrs") or {}).items() if v is not None}))
            _fill(el, n)


def json_to_doc(nodes: list[Node]) -> Doc:
    doc = Doc()
    write_json(doc, nodes)
    return doc


# ============================================================ 结构规范化


def _wrap_inline(content: list[Node]) -> list[Node]:
    """把块容器里散落的内联节点包进段落。"""
    out: list[Node] = []
    buf: list[Node] = []
    for c in content:
        if c.get("type") in INLINE_TYPES:
            buf.append(c)
        else:
            if buf:
                out.append({"type": "paragraph", "content": buf})
                buf = []
            out.append(c)
    if buf:
        out.append({"type": "paragraph", "content": buf})
    return out


def normalize(nodes: list[Node]) -> list[Node]:
    out = []
    for n in _wrap_inline(nodes):
        t = n.get("type")
        content = n.get("content") or []
        if t in _LISTS:
            item_type = _LISTS[t]
            items = []
            for c in content:
                if c.get("type") not in ("listItem", "taskItem"):
                    c = {"type": item_type, "content": [c]}
                c = {**c, "type": item_type}
                if item_type == "taskItem":
                    c["attrs"] = {"checked": bool((c.get("attrs") or {}).get("checked", False))}
                else:
                    c.pop("attrs", None)
                c["content"] = normalize(c.get("content") or []) or [{"type": "paragraph"}]
                if c["content"][0]["type"] != "paragraph":
                    c["content"].insert(0, {"type": "paragraph"})
                items.append(c)
            if items:
                out.append({**n, "content": items})
        elif t in _BLOCK_CONTAINERS:
            out.append({**n, "content": normalize(content) or [{"type": "paragraph"}]})
        elif t == "table":
            rows = []
            for r in content:
                cells = []
                for cell in r.get("content") or []:
                    attrs = {"colspan": 1, "rowspan": 1, **(cell.get("attrs") or {})}
                    cells.append({"type": cell.get("type", "tableCell"), "attrs": attrs, "content": normalize(cell.get("content") or []) or [{"type": "paragraph"}]})
                if cells:
                    rows.append({"type": "tableRow", "content": cells})
            if rows:
                out.append({"type": "table", "content": rows})
        elif t == "codeBlock":
            text = "".join(c.get("text", "") for c in content)
            if text.endswith("\n"):
                text = text[:-1]
            node = {"type": "codeBlock", "attrs": {"language": (n.get("attrs") or {}).get("language")}}
            if text:
                node["content"] = [{"type": "text", "text": text}]
            out.append(node)
        elif t in ("paragraph", "heading"):
            node = dict(n)
            if t == "heading":
                level = int((n.get("attrs") or {}).get("level", 1))
                node["attrs"] = {"level": min(max(level, 1), 6)}
            inline = [_clean_atom(c) for c in content if c.get("type") in INLINE_TYPES]
            inline = [c for c in inline if c is not None]
            if inline:
                node["content"] = inline
            else:
                node.pop("content", None)
            out.append(node)
            # 段落里的图片、公式块提出来作为独立块
            out.extend(c for c in content if c.get("type") in ("image", "mathBlock"))
        elif t == "mathBlock":
            out.append({"type": "mathBlock", "attrs": {"latex": str((n.get("attrs") or {}).get("latex") or "")}})
        else:
            out.append(n)
    return out


def _clean_atom(c: Node) -> Node | None:
    """规范内联节点的属性；无法识别的返回 None。"""
    t = c.get("type")
    if t not in _ATOMS:
        return c
    a = c.get("attrs") or {}
    if t == "pageLink":
        pid = a.get("id")
        title = str(a.get("title") or "")
        if pid and not re.fullmatch(_UUID, str(pid)):
            pid = None
        if not pid and not title:
            return None
        return {"type": "pageLink", "attrs": {"id": str(pid) if pid else None, "title": title[:500]}}
    if t == "tag":
        from .ydoc_utils import normalize_tag

        name = normalize_tag(str(a.get("name") or ""))
        return {"type": "tag", "attrs": {"name": name}} if name else None
    return {"type": "mathInline", "attrs": {"latex": str(a.get("latex") or "")}}


# ============================================================ HTML → JSON


class _HTMLToJSON(HTMLParser):
    _MARK_TAGS = {"strong": "bold", "b": "bold", "em": "italic", "i": "italic", "u": "underline", "s": "strike",
                  "del": "strike", "strike": "strike", "code": "code", "mark": "highlight"}
    _SKIP = {"script", "style", "head", "title", "meta", "link", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root: Node = {"type": "doc", "content": []}
        self.stack: list[Node] = [self.root]
        self.marks: list[dict] = []
        self.mark_tags: list[str] = []
        self.pre = 0
        self.skip = 0
        # 页面链接 / 标签 / 公式等原子节点：其内部文字已体现在属性中，解析时跳过
        self.atom_tag: str | None = None
        self.atom_depth = 0

    @property
    def cur(self) -> Node:
        return self.stack[-1]

    def _push(self, node: Node) -> None:
        self.cur.setdefault("content", []).append(node)
        self.stack.append(node)

    def _pop(self, types: set[str]) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i]["type"] in types:
                del self.stack[i:]
                return

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self._SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if self.atom_tag:
            if tag == self.atom_tag:
                self.atom_depth += 1
            return
        dt = a.get("data-type")
        if dt in _ATOMS and tag in ("span", "a"):
            if dt == "pageLink":
                node = {"type": "pageLink", "attrs": {"id": a.get("data-id") or None, "title": a.get("data-title") or ""}}
            elif dt == "tag":
                node = {"type": "tag", "attrs": {"name": a.get("data-name") or ""}}
            else:
                node = {"type": "mathInline", "attrs": {"latex": a.get("data-latex") or ""}}
            self.cur.setdefault("content", []).append(node)
            self.atom_tag, self.atom_depth = tag, 1
            return
        if dt == "mathBlock" and tag == "div":
            self.cur.setdefault("content", []).append({"type": "mathBlock", "attrs": {"latex": a.get("data-latex") or ""}})
            self.atom_tag, self.atom_depth = tag, 1
            return
        if tag == "p" or tag == "div" and self.cur["type"] in ("doc", "blockquote", "listItem", "taskItem", "tableCell", "tableHeader"):
            if tag == "p" or not any(k in a for k in ("data-type",)):
                self._push({"type": "paragraph"})
        elif re.fullmatch(r"h[1-6]", tag):
            self._push({"type": "heading", "attrs": {"level": int(tag[1])}})
        elif tag == "ul":
            self._push({"type": "taskList" if a.get("data-type") == "taskList" else "bulletList"})
        elif tag == "ol":
            self._push({"type": "orderedList"})
        elif tag == "li":
            if self.cur["type"] == "taskList":
                self._push({"type": "taskItem", "attrs": {"checked": a.get("data-checked") == "true"}})
            else:
                self._push({"type": "listItem"})
        elif tag == "input" and a.get("type") == "checkbox" and self.cur["type"] in ("listItem", "taskItem", "paragraph"):
            item = next((n for n in reversed(self.stack) if n["type"] in ("listItem", "taskItem")), None)
            if item is not None:
                item["type"] = "taskItem"
                item["attrs"] = {"checked": "checked" in a}
                parent = self.stack[self.stack.index(item) - 1]
                parent["type"] = "taskList"
        elif tag == "blockquote":
            self._push({"type": "blockquote"})
        elif tag == "pre":
            self.pre += 1
            self._push({"type": "codeBlock", "attrs": {"language": None}})
        elif tag == "code" and self.pre:
            m = re.search(r"language-([\w+-]+)", a.get("class") or "")
            if m:
                self.cur.setdefault("attrs", {})["language"] = m.group(1)
        elif tag == "hr":
            self.cur.setdefault("content", []).append({"type": "horizontalRule"})
        elif tag == "br":
            if self.pre:
                self._text("\n")
            else:
                self.cur.setdefault("content", []).append({"type": "hardBreak"})
        elif tag == "img":
            if a.get("src"):
                self.cur.setdefault("content", []).append({"type": "image", "attrs": {"src": a["src"], "alt": a.get("alt"), "title": a.get("title")}})
        elif tag == "table":
            self._push({"type": "table"})
        elif tag == "tr":
            self._push({"type": "tableRow"})
        elif tag in ("td", "th"):
            attrs = {"colspan": int(a.get("colspan") or 1), "rowspan": int(a.get("rowspan") or 1)}
            self._push({"type": "tableHeader" if tag == "th" else "tableCell", "attrs": attrs})
        elif tag == "a":
            self.marks.append({"type": "link", "attrs": {"href": a.get("href") or "", "target": "_blank"}})
            self.mark_tags.append(tag)
        elif tag in self._MARK_TAGS and not self.pre:
            self.marks.append({"type": self._MARK_TAGS[tag]})
            self.mark_tags.append(tag)

    def handle_endtag(self, tag):
        if tag in self._SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if self.atom_tag:
            if tag == self.atom_tag:
                self.atom_depth -= 1
                if self.atom_depth == 0:
                    self.atom_tag = None
            return
        mapping = {
            "p": {"paragraph"}, "div": {"paragraph"}, "ul": {"bulletList", "taskList"}, "ol": {"orderedList"},
            "li": {"listItem", "taskItem"}, "blockquote": {"blockquote"}, "pre": {"codeBlock"}, "table": {"table"},
            "tr": {"tableRow"}, "td": {"tableCell", "tableHeader"}, "th": {"tableCell", "tableHeader"},
        }
        if re.fullmatch(r"h[1-6]", tag):
            self._pop({"heading"})
        elif tag in mapping:
            if tag == "pre":
                self.pre = max(0, self.pre - 1)
            if tag == "div" and self.cur["type"] != "paragraph":
                return
            self._pop(mapping[tag])
        elif tag in self.mark_tags:
            idx = len(self.mark_tags) - 1 - self.mark_tags[::-1].index(tag)
            del self.mark_tags[idx]
            del self.marks[idx]

    def _text(self, text: str) -> None:
        node: Node = {"type": "text", "text": text}
        if self.marks:
            seen = {}
            for m in self.marks:
                seen[m["type"]] = m
            node["marks"] = list(seen.values())
        self.cur.setdefault("content", []).append(node)

    def handle_data(self, data):
        if self.skip or self.atom_tag:
            return
        if not self.pre:
            data = re.sub(r"\s+", " ", data)
            if not data.strip() and self.cur["type"] in ("doc", "bulletList", "orderedList", "taskList", "table", "tableRow", "blockquote", "listItem", "taskItem", "tableCell", "tableHeader"):
                return
        if data:
            self._text(data)


def _trim_paragraph_space(nodes: list[Node]) -> None:
    for n in nodes:
        content = n.get("content")
        if not content:
            continue
        if n["type"] in ("paragraph", "heading"):
            # 只去掉段首、段尾文字的空白；夹在链接、标签等内联节点之间的空格要保留
            if content[0].get("type") == "text":
                content[0]["text"] = content[0]["text"].lstrip()
            if content[-1].get("type") == "text":
                content[-1]["text"] = content[-1]["text"].rstrip()
            n["content"] = [c for c in content if c.get("type") != "text" or c.get("text")]
            if not n["content"]:
                del n["content"]
        elif n["type"] != "codeBlock":
            _trim_paragraph_space(content)


def html_to_json(html: str) -> list[Node]:
    parser = _HTMLToJSON()
    parser.feed(html)
    parser.close()
    nodes = parser.root.get("content", [])
    _trim_paragraph_space(nodes)
    nodes = normalize(nodes)
    # Markdown 风格的待办：「[ ] xxx」「[x] xxx」
    _convert_markdown_tasks(nodes)
    return normalize(nodes)


def _convert_markdown_tasks(nodes: list[Node]) -> None:
    for n in nodes:
        if n.get("type") == "bulletList":
            items = n.get("content") or []
            checks = []
            for item in items:
                para = (item.get("content") or [{}])[0]
                first = (para.get("content") or [{}])[0]
                m = re.match(r"^\[( |x|X)\]\s*", first.get("text", "")) if first.get("type") == "text" else None
                checks.append(m)
            if items and all(checks):
                n["type"] = "taskList"
                for item, m in zip(items, checks):
                    item["type"] = "taskItem"
                    item["attrs"] = {"checked": m.group(1).lower() == "x"}
                    first = item["content"][0]["content"][0]
                    first["text"] = first["text"][m.end():]
        for c in n.get("content") or []:
            if isinstance(c, dict):
                _convert_markdown_tasks([c])


_FENCE = re.compile(r"^\s*(```+|~~~+)")
_CODE_SPAN = re.compile(r"(`+)(.+?)\1")
_MD_PAGE_LINK = re.compile(r"\[([^\]\n]+)\]\((?:https?://[^)\s]*?)?/p/(" + _UUID + r")\)")
_WIKILINK = re.compile(r"(?<!!)\[\[([^\[\]|#\n]+)(?:#[^\[\]|\n]*)?(?:\|([^\[\]\n]+))?\]\]")
_INLINE_MATH = re.compile(r"(?<![\\$])\$(?![\s$])([^$\n]+?)(?<![\s\\])\$(?![\d$])")
_TAG = re.compile(r"(?:(?<=^)|(?<=[\s(（，。、；：,;]))#([\w\u4e00-\u9fff][\w\u4e00-\u9fff/-]*)")


def _attr(v: str) -> str:
    return htmllib.escape(v, quote=True)


def _md_inline_pre(text: str) -> str:
    """Markdown 行内扩展语法 → 占位 HTML：[[页面]]、[文字](/p/id)、$公式$、#标签。"""
    text = text.replace("\\$", "&#36;")
    text = _MD_PAGE_LINK.sub(lambda m: f'<span data-type="pageLink" data-id="{m.group(2)}" data-title="{_attr(m.group(1))}"></span>', text)
    text = _WIKILINK.sub(lambda m: f'<span data-type="pageLink" data-title="{_attr(m.group(1).strip())}"></span>', text)
    text = _INLINE_MATH.sub(lambda m: f'<span data-type="mathInline" data-latex="{_attr(m.group(1))}"></span>', text)

    def tag(m: re.Match) -> str:
        name = m.group(1)
        if name.isdigit():  # 「#1」这类编号不是标签
            return m.group(0)
        return f'<span data-type="tag" data-name="{_attr(name)}"></span>'

    return _TAG.sub(tag, text)


def _md_line_pre(line: str) -> str:
    # 跳过行内代码
    out, pos = [], 0
    for m in _CODE_SPAN.finditer(line):
        out.append(_md_inline_pre(line[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_md_inline_pre(line[pos:]))
    return "".join(out)


def _md_preprocess(md: str) -> str:
    lines: list[str] = []
    fence: str | None = None
    math: list[str] | None = None

    def math_block(latex: str) -> None:
        lines.extend(["", f'<div data-type="mathBlock" data-latex="{_attr(latex.strip())}"></div>', ""])

    for line in md.splitlines():
        stripped = line.strip()
        if math is not None:
            if stripped.endswith("$$"):
                if stripped != "$$":
                    math.append(stripped[:-2])
                math_block("\n".join(math))
                math = None
            else:
                math.append(line)
            continue
        m = _FENCE.match(line)
        if m:
            if fence is None:
                fence = m.group(1)[:3]
            elif m.group(1).startswith(fence):
                fence = None
            lines.append(line)
            continue
        if fence is not None:
            lines.append(line)
            continue
        if stripped.startswith("$$"):
            rest = stripped[2:]
            if len(rest) >= 2 and rest.endswith("$$"):
                math_block(rest[:-2])
            else:
                math = [rest] if rest else []
            continue
        lines.append(_md_line_pre(line))
    if math is not None:  # 没有闭合的公式块按原文保留
        lines.append("$$")
        lines.extend(math)
    return "\n".join(lines)


def markdown_to_json(md: str) -> list[Node]:
    import markdown

    html = markdown.markdown(_md_preprocess(md), extensions=["extra", "sane_lists"])
    return html_to_json(html)


def docx_to_json(data: bytes) -> list[Node]:
    import mammoth

    result = mammoth.convert_to_html(io.BytesIO(data))
    return html_to_json(result.value)


def text_to_json(text: str) -> list[Node]:
    return [{"type": "paragraph", "content": [{"type": "text", "text": line}]} if line else {"type": "paragraph"} for line in text.splitlines()]


# ============================================================ JSON → HTML


def _esc(s: str) -> str:
    return htmllib.escape(s, quote=True)


_SAFE_URL = re.compile(r"^(https?:|mailto:|tel:|/|#|\.|[^:/?#]+(/|$))", re.I)


def safe_url(url: str, allow_data_image: bool = False) -> str:
    """过滤 javascript: 等危险地址（导出和预览的 HTML 会在浏览器中打开）。"""
    url = (url or "").strip()
    if allow_data_image and url.lower().startswith("data:image/"):
        return url
    return url if _SAFE_URL.match(url) else "#"


_LINK_BASE: contextvars.ContextVar[str] = contextvars.ContextVar("link_base", default="")


def _atom_html(c: Node) -> str:
    a = c.get("attrs") or {}
    if c["type"] == "pageLink":
        title = a.get("title") or "无标题"
        if not a.get("id"):
            return f'<span data-type="pageLink" data-title="{_esc(title)}">{_esc(title)}</span>'
        return (f'<a href="{_esc(_LINK_BASE.get())}/p/{_esc(a["id"])}" data-type="pageLink" data-id="{_esc(a["id"])}" '
                f'data-title="{_esc(title)}">{_esc(title)}</a>')
    if c["type"] == "tag":
        return f'<span data-type="tag" data-name="{_esc(a.get("name") or "")}" class="tag">#{_esc(a.get("name") or "")}</span>'
    latex = a.get("latex") or ""
    return f'<span data-type="mathInline" data-latex="{_esc(latex)}" class="math">{_esc(latex)}</span>'


def _inline_html(content: list[Node]) -> str:
    out = []
    for c in content:
        if c["type"] == "hardBreak":
            out.append("<br>")
            continue
        if c["type"] in _ATOMS:
            out.append(_atom_html(c))
            continue
        if c["type"] != "text":
            continue
        s = _esc(c["text"])
        marks = sorted(c.get("marks", []), key=lambda m: _MARK_ORDER.index(m["type"]) if m["type"] in _MARK_ORDER else 99)
        for m in reversed(marks):
            t = m["type"]
            if t == "link":
                s = f'<a href="{_esc(safe_url((m.get("attrs") or {}).get("href", "")))}">{s}</a>'
            else:
                tag = {"bold": "strong", "italic": "em", "underline": "u", "strike": "s", "code": "code", "highlight": "mark"}.get(t)
                if tag:
                    s = f"<{tag}>{s}</{tag}>"
        out.append(s)
    return "".join(out)


def json_to_html(nodes: list[Node], image_resolver=None, link_base: str | None = None) -> str:
    """link_base：页面链接的地址前缀（导出独立文件时传入系统对外地址）。"""
    if link_base is not None:
        token = _LINK_BASE.set(link_base.rstrip("/"))
        try:
            return json_to_html(nodes, image_resolver)
        finally:
            _LINK_BASE.reset(token)
    out = []
    for n in nodes:
        t = n["type"]
        content = n.get("content") or []
        attrs = n.get("attrs") or {}
        if t == "paragraph":
            out.append(f"<p>{_inline_html(content)}</p>")
        elif t == "heading":
            lv = attrs.get("level", 1)
            out.append(f"<h{lv}>{_inline_html(content)}</h{lv}>")
        elif t == "bulletList":
            out.append(f"<ul>{json_to_html(content, image_resolver)}</ul>")
        elif t == "orderedList":
            out.append(f"<ol>{json_to_html(content, image_resolver)}</ol>")
        elif t == "taskList":
            out.append(f'<ul data-type="taskList">{json_to_html(content, image_resolver)}</ul>')
        elif t == "listItem":
            out.append(f"<li>{json_to_html(content, image_resolver)}</li>")
        elif t == "taskItem":
            checked = bool(attrs.get("checked"))
            box = '<input type="checkbox" disabled' + (" checked" if checked else "") + ">"
            out.append(f'<li data-type="taskItem" data-checked="{str(checked).lower()}">{box} {json_to_html(content, image_resolver)}</li>')
        elif t == "blockquote":
            out.append(f"<blockquote>{json_to_html(content, image_resolver)}</blockquote>")
        elif t == "codeBlock":
            lang = attrs.get("language")
            cls = f' class="language-{_esc(lang)}"' if lang else ""
            out.append(f"<pre><code{cls}>{_esc(''.join(c.get('text', '') for c in content))}</code></pre>")
        elif t == "horizontalRule":
            out.append("<hr>")
        elif t == "mathBlock":
            latex = attrs.get("latex") or ""
            out.append(f'<div data-type="mathBlock" data-latex="{_esc(latex)}" class="math-block">{_esc(latex)}</div>')
        elif t == "image":
            src = attrs.get("src", "")
            if image_resolver:
                src = image_resolver(src) or src
            out.append(f'<img src="{_esc(safe_url(src, allow_data_image=True))}" alt="{_esc(attrs.get("alt") or "")}">')
        elif t == "table":
            out.append(f"<table>{json_to_html(content, image_resolver)}</table>")
        elif t == "tableRow":
            out.append(f"<tr>{json_to_html(content, image_resolver)}</tr>")
        elif t in ("tableCell", "tableHeader"):
            tag = "th" if t == "tableHeader" else "td"
            span = "".join(f' {k}="{int(attrs[k])}"' for k in ("colspan", "rowspan") if int(attrs.get(k) or 1) > 1)
            out.append(f"<{tag}{span}>{json_to_html(content, image_resolver)}</{tag}>")
    return "".join(out)


EXPORT_CSS = """
body{max-width:820px;margin:40px auto;padding:0 24px;font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.75;color:#1f2330}
h1,h2,h3{line-height:1.3}table{border-collapse:collapse;width:100%}th,td{border:1px solid #ddd;padding:6px 10px;text-align:left}
th{background:#f6f6f8}pre{background:#f6f6f8;padding:12px 16px;border-radius:6px;overflow:auto}code{font-family:Consolas,Menlo,monospace}
blockquote{border-left:3px solid #333;margin:0;padding:2px 14px;color:#555}img{max-width:100%}ul[data-type=taskList]{list-style:none;padding-left:4px}
mark{background:#fff3a3}.tag{color:#4b4fc4;background:#eef0ff;border-radius:4px;padding:0 4px}
.math,.math-block{font-family:'Cambria Math','Times New Roman',serif}.math-block{display:block;text-align:center;margin:12px 0}
"""


def html_document(title: str, body: str) -> str:
    return (
        f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>{_esc(title)}</title>'
        f"<style>{EXPORT_CSS}</style></head><body><h1>{_esc(title)}</h1>{body}</body></html>"
    )


# ============================================================ JSON → Markdown


# Markdown 导出选项：wiki 为 {页面 id: 笔记名} 时页面链接输出为 [[笔记名]]（Obsidian 兼容），否则为 [标题](/p/id)
_MD_WIKI: contextvars.ContextVar[dict | None] = contextvars.ContextVar("md_wiki", default=None)


def _atom_md(c: Node) -> str:
    a = c.get("attrs") or {}
    if c["type"] == "pageLink":
        title = (a.get("title") or "无标题").replace("]", "\\]")
        wiki = _MD_WIKI.get()
        pid = a.get("id")
        if wiki is not None and pid in wiki:
            return f"[[{wiki[pid]}]]"
        # 导出范围以外（或普通 Markdown 导出）的页面：指回位面的链接
        return f"[{title}]({_LINK_BASE.get()}/p/{pid})" if pid else f"[[{title}]]"
    if c["type"] == "tag":
        return f"#{a.get('name') or ''}"
    return f"${a.get('latex') or ''}$"


def _inline_md(content: list[Node]) -> str:
    out = []
    for c in content:
        if c["type"] == "hardBreak":
            out.append("  \n")
            continue
        if c["type"] in _ATOMS:
            out.append(_atom_md(c))
            continue
        if c["type"] != "text":
            continue
        s = c["text"]
        marks = {m["type"]: m for m in c.get("marks", [])}
        if "code" in marks:
            s = f"`{s}`"
        else:
            s = re.sub(r"([\\`*_\[\]$])", r"\\\1", s)
            s = re.sub(r"(^|(?<=\s))#(?=[\w\u4e00-\u9fff])", r"\\#", s)
            if "bold" in marks:
                s = f"**{s}**"
            if "italic" in marks:
                s = f"*{s}*"
            if "strike" in marks:
                s = f"~~{s}~~"
            if "highlight" in marks:
                s = f"=={s}=="
        if "link" in marks:
            s = f"[{s}]({(marks['link'].get('attrs') or {}).get('href', '')})"
        out.append(s)
    return "".join(out)


def _md_blocks(nodes: list[Node], indent: str = "") -> list[str]:
    blocks: list[str] = []
    for n in nodes:
        t = n["type"]
        content = n.get("content") or []
        attrs = n.get("attrs") or {}
        if t == "paragraph":
            blocks.append(indent + _inline_md(content))
        elif t == "heading":
            blocks.append(indent + "#" * int(attrs.get("level", 1)) + " " + _inline_md(content))
        elif t in ("bulletList", "orderedList", "taskList"):
            lines = []
            for i, item in enumerate(content, 1):
                if t == "bulletList":
                    marker = "- "
                elif t == "orderedList":
                    marker = f"{i}. "
                else:
                    marker = "- [x] " if (item.get("attrs") or {}).get("checked") else "- [ ] "
                sub = _md_blocks(item.get("content") or [], indent + " " * len(marker))
                first = sub[0][len(indent) + len(marker):] if sub else ""
                lines.append(indent + marker + first.lstrip())
                lines.extend(sub[1:])
            blocks.append("\n".join(lines))
        elif t == "blockquote":
            inner = "\n\n".join(_md_blocks(content))
            blocks.append("\n".join(indent + "> " + line if line else indent + ">" for line in inner.splitlines()))
        elif t == "codeBlock":
            code = "".join(c.get("text", "") for c in content)
            blocks.append(f"{indent}```{attrs.get('language') or ''}\n{code}\n{indent}```")
        elif t == "horizontalRule":
            blocks.append(indent + "---")
        elif t == "mathBlock":
            blocks.append(f"{indent}$$\n{attrs.get('latex') or ''}\n{indent}$$")
        elif t == "image":
            blocks.append(f"{indent}![{attrs.get('alt') or ''}]({attrs.get('src', '')})")
        elif t == "table":
            rows = []
            for r in content:
                cells = []
                for cell in r.get("content") or []:
                    text = " ".join(_md_blocks(cell.get("content") or [])).replace("|", "\\|").replace("\n", " ")
                    cells.append(text)
                rows.append(cells)
            if rows:
                width = max(len(r) for r in rows)
                rows = [r + [""] * (width - len(r)) for r in rows]
                lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
                lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
                blocks.append("\n".join(indent + line for line in lines))
    return blocks


def json_to_markdown(nodes: list[Node], wiki: dict | None = None, link_base: str = "") -> str:
    t1 = _MD_WIKI.set(wiki)
    t2 = _LINK_BASE.set(link_base.rstrip("/"))
    try:
        return "\n\n".join(_md_blocks(nodes)).strip() + "\n"
    finally:
        _MD_WIKI.reset(t1)
        _LINK_BASE.reset(t2)


# ============================================================ JSON → Word


def json_to_docx(title: str, nodes: list[Node], image_loader=None) -> bytes:
    """image_loader(src) -> bytes | None，用于把站内图片嵌入文档。"""
    from docx import Document
    from docx.enum.text import WD_COLOR_INDEX
    from docx.shared import Pt, RGBColor

    d = Document()
    style = d.styles["Normal"]
    style.font.name = "Microsoft YaHei"
    style.element.rPr.rFonts.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia", "Microsoft YaHei")
    d.add_heading(title or "无标题", 0)

    def runs(par, content):
        for c in content:
            if c["type"] == "hardBreak":
                par.add_run().add_break()
                continue
            if c["type"] in _ATOMS:
                a = c.get("attrs") or {}
                if c["type"] == "pageLink":
                    r = par.add_run(a.get("title") or "无标题")
                    r.underline = True
                    r.font.color.rgb = RGBColor(0x3B, 0x3F, 0xB6)
                elif c["type"] == "tag":
                    r = par.add_run(f"#{a.get('name') or ''}")
                    r.font.color.rgb = RGBColor(0x4B, 0x4F, 0xC4)
                else:
                    r = par.add_run(a.get("latex") or "")
                    r.font.name = "Cambria Math"
                continue
            if c["type"] != "text":
                continue
            marks = {m["type"]: m for m in c.get("marks", [])}
            r = par.add_run(c["text"])
            r.bold = "bold" in marks or None
            r.italic = "italic" in marks or None
            r.underline = "underline" in marks or "link" in marks or None
            r.font.strike = "strike" in marks or None
            if "code" in marks:
                r.font.name = "Consolas"
            if "highlight" in marks:
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW
            if "link" in marks:
                r.font.color.rgb = RGBColor(0x3B, 0x3F, 0xB6)

    def blocks(nodes, list_style=None, level=0, container=None):
        target = container or d
        for n in nodes:
            t = n["type"]
            content = n.get("content") or []
            attrs = n.get("attrs") or {}
            if t == "paragraph":
                p = target.add_paragraph(style=list_style) if list_style else target.add_paragraph()
                runs(p, content)
                list_style = None  # 列表项中只有第一段带项目符号
            elif t == "heading":
                if container is None:
                    runs(d.add_heading(level=min(int(attrs.get("level", 1)), 9)), content)
                else:
                    p = target.add_paragraph()
                    runs(p, content)
            elif t in ("bulletList", "orderedList", "taskList"):
                for item in content:
                    style_name = "List Number" if t == "orderedList" else "List Bullet"
                    if level:
                        style_name += f" {min(level + 1, 3)}"
                    inner = item.get("content") or []
                    if t == "taskList" and inner and inner[0]["type"] == "paragraph":
                        mark = "☑ " if (item.get("attrs") or {}).get("checked") else "☐ "
                        inner = [{**inner[0], "content": [{"type": "text", "text": mark}] + (inner[0].get("content") or [])}] + inner[1:]
                        style_name = None
                    first, rest = inner[:1], inner[1:]
                    blocks(first, style_name, level, container)
                    for sub in rest:
                        blocks([sub], None, level + 1 if sub["type"] in _LISTS else level, container)
            elif t == "blockquote":
                for sub in content:
                    if sub["type"] == "paragraph":
                        p = target.add_paragraph(style="Quote") if container is None else target.add_paragraph()
                        runs(p, sub.get("content") or [])
                    else:
                        blocks([sub], None, level, container)
            elif t == "codeBlock":
                p = target.add_paragraph()
                r = p.add_run("".join(c.get("text", "") for c in content))
                r.font.name = "Consolas"
                r.font.size = Pt(9.5)
            elif t == "horizontalRule":
                target.add_paragraph("—" * 20)
            elif t == "mathBlock":
                p = target.add_paragraph()
                r = p.add_run(attrs.get("latex") or "")
                r.font.name = "Cambria Math"
            elif t == "image":
                data = image_loader(attrs.get("src", "")) if image_loader else None
                if data and container is None:
                    try:
                        from docx.shared import Cm

                        d.add_picture(io.BytesIO(data), width=Cm(15))
                        continue
                    except Exception:  # noqa: BLE001 - 无法识别的图片格式
                        pass
                target.add_paragraph(f"[图片 {attrs.get('alt') or attrs.get('src', '')}]")
            elif t == "table":
                rows = content
                width = max((len(r.get("content") or []) for r in rows), default=0)
                if not width:
                    continue
                table = d.add_table(rows=len(rows), cols=width)
                table.style = "Table Grid"
                for i, r in enumerate(rows):
                    for j, cell in enumerate(r.get("content") or []):
                        tc = table.cell(i, j)
                        tc.text = ""
                        par = tc.paragraphs[0]
                        cell_blocks = cell.get("content") or []
                        for k, cb in enumerate(cell_blocks):
                            p = par if k == 0 else tc.add_paragraph()
                            runs(p, cb.get("content") or [])
                            if cell["type"] == "tableHeader":
                                for run in p.runs:
                                    run.bold = True

    blocks(nodes)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def data_uri(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"
