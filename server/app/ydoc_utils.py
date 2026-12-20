"""Yjs 文档工具：从编辑器的 Yjs 文档中抽取纯文本，用于搜索与 AI。"""

from pycrdt import Doc, XmlElement, XmlFragment, XmlText

# 编辑器（TipTap Collaboration 扩展）默认使用名为 "default" 的 XmlFragment
FRAGMENT_NAME = "default"

_INLINE = {"text", "hardBreak", "mention", "pageLink", "tag", "mathInline"}

# 第五阶段新增的节点：页面链接 [[ ]]、#标签、数学公式
TAG_MAX = 100


def _walk(node, out: list[str]) -> None:
    for child in node.children:
        if isinstance(child, XmlText):
            out.append(_plain(child))
        elif isinstance(child, XmlElement):
            if child.tag == "hardBreak":
                out.append("\n")
                continue
            if child.tag == "image":
                alt = dict(child.attributes).get("alt")
                if alt:
                    out.append(f"[图片 {alt}]")
                continue
            attrs = dict(child.attributes)
            if child.tag == "pageLink":
                out.append(str(attrs.get("title") or ""))
                continue
            if child.tag == "tag":
                out.append(f"#{attrs.get('name') or ''}")
                continue
            if child.tag == "mathInline":
                out.append(str(attrs.get("latex") or ""))
                continue
            if child.tag == "mathBlock":
                out.append(str(attrs.get("latex") or "") + "\n")
                continue
            before = len(out)
            _walk(child, out)
            if child.tag not in _INLINE and len(out) > before:
                out.append("\n")


def _plain(text: XmlText) -> str:
    # XmlText 的 diff() 返回 [(片段, 格式属性), ...]，只取片段即可去掉加粗等格式标记
    return "".join(str(chunk) for chunk, _ in text.diff())


def extract_text(doc: Doc) -> str:
    fragment = doc.get(FRAGMENT_NAME, type=XmlFragment)
    out: list[str] = []
    _walk(fragment, out)
    lines = [line.strip() for line in "".join(out).splitlines()]
    return "\n".join(line for line in lines if line)


def extract_refs(doc: Doc) -> tuple[dict[str, int], set[str]]:
    """抽取正文中引用的页面（id → 次数）与标签。"""
    links: dict[str, int] = {}
    tags: set[str] = set()

    def walk(node) -> None:
        for child in node.children:
            if not isinstance(child, XmlElement):
                continue
            if child.tag == "pageLink":
                pid = dict(child.attributes).get("id")
                if pid:
                    links[str(pid)] = links.get(str(pid), 0) + 1
            elif child.tag == "tag":
                name = normalize_tag(str(dict(child.attributes).get("name") or ""))
                if name:
                    tags.add(name)
            else:
                walk(child)

    walk(doc.get(FRAGMENT_NAME, type=XmlFragment))
    return links, tags


def normalize_tag(name: str) -> str:
    """标签不区分大小写，去掉开头的 # 与首尾空白。"""
    return name.strip().lstrip("#").strip().lower()[:TAG_MAX]


def doc_from_state(state: bytes | None) -> Doc:
    doc = Doc()
    if state:
        doc.apply_update(state)
    return doc
