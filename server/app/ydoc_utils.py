"""Yjs 文档工具：从编辑器的 Yjs 文档中抽取纯文本，用于搜索与 AI。"""

from pycrdt import Doc, XmlElement, XmlFragment, XmlText

# 编辑器（TipTap Collaboration 扩展）默认使用名为 "default" 的 XmlFragment
FRAGMENT_NAME = "default"

_INLINE = {"text", "hardBreak", "mention"}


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


def doc_from_state(state: bytes | None) -> Doc:
    doc = Doc()
    if state:
        doc.apply_update(state)
    return doc
