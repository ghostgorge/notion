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
