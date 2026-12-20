import DOMPurify from 'dompurify'
import { marked } from 'marked'

/** 大模型输出的 Markdown → 安全的 HTML（去掉脚本、事件属性、图片和非 http 链接）。 */
export function renderMarkdown(md: string): string {
  const html = marked.parse(md, { async: false, gfm: true, breaks: true }) as string
  return DOMPurify.sanitize(html, {
    FORBID_TAGS: ['img', 'style', 'iframe', 'form', 'input', 'video', 'audio', 'svg'],
    ALLOWED_URI_REGEXP: /^(?:https?:|mailto:|\/)/i,
  })
}

/** 粗略判断一段纯文本是否是 Markdown（用于智能粘贴；普通一句话不转换） */
export function looksLikeMarkdown(text: string): boolean {
  if (!text || text.length > 2_000_000) return false
  const block = /^(#{1,6}\s|\s*[-*+]\s|\s*\d+\.\s|>\s|```|~~~|\|.+\|\s*$|\s*- \[[ xX]\]\s|\$\$\s*$|---\s*$)/m
  const inline = /\[\[[^\]\n]+\]\]|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\([^)\s]+\)|!\[[^\]\n]*\]\([^)\s]+\)|`[^`\n]+`|(^|\s)#[^\s#\d][^\s#]*|\$[^$\s][^$\n]*\$/
  return block.test(text) || inline.test(text)
}
