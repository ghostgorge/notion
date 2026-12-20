import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import DOMPurify from 'dompurify'
import { api } from '../lib/api'
import { refStore } from '../lib/refs'
import { pageTitle } from '../lib/util'

const cache = new Map<string, Promise<string>>()

function load(id: string): Promise<string> {
  let p = cache.get(id)
  if (!p) {
    p = api
      .pageContent(id, 'html')
      .then((r) => DOMPurify.sanitize(r.content, { FORBID_TAGS: ['style', 'form', 'input'] }))
      .catch(() => '')
    cache.set(id, p)
    setTimeout(() => cache.delete(id), 60000)
  }
  return p
}

/** 悬停预览：鼠标停在页面链接（带 data-preview-id 的元素）上片刻，浮出该页内容摘要 */
export default function LinkPreview() {
  const [state, setState] = useState<{ id: string; rect: DOMRect; html: string | null } | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const hideTimer = useRef<number | undefined>(undefined)
  const current = useRef<string | null>(null)

  useEffect(() => {
    const over = (e: MouseEvent) => {
      const target = (e.target as HTMLElement).closest?.('[data-preview-id]') as HTMLElement | null
      if ((e.target as HTMLElement).closest?.('.link-preview')) {
        window.clearTimeout(hideTimer.current)
        return
      }
      if (!target) {
        window.clearTimeout(timer.current)
        if (current.current) {
          window.clearTimeout(hideTimer.current)
          hideTimer.current = window.setTimeout(() => {
            current.current = null
            setState(null)
          }, 250)
        }
        return
      }
      const id = target.getAttribute('data-preview-id')!
      window.clearTimeout(hideTimer.current)
      if (current.current === id) return
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => {
        current.current = id
        const rect = target.getBoundingClientRect()
        setState({ id, rect, html: null })
        load(id).then((html) => current.current === id && setState({ id, rect, html }))
      }, 500)
    }
    const hide = () => {
      window.clearTimeout(timer.current)
      current.current = null
      setState(null)
    }
    document.addEventListener('mouseover', over)
    document.addEventListener('mousedown', hide)
    window.addEventListener('scroll', hide, true)
    return () => {
      document.removeEventListener('mouseover', over)
      document.removeEventListener('mousedown', hide)
      window.removeEventListener('scroll', hide, true)
    }
  }, [])

  if (!state) return null
  const info = refStore.get(state.id)
  const below = state.rect.bottom + 340 < window.innerHeight
  const left = Math.max(12, Math.min(state.rect.left, window.innerWidth - 432))
  const style = below ? { left, top: state.rect.bottom + 6 } : { left, bottom: window.innerHeight - state.rect.top + 6 }
  return createPortal(
    <div className="link-preview popover" style={style}>
      <div className="link-preview-title">
        {info?.icon || '📄'} {pageTitle(info?.title ?? '')}
      </div>
      {state.html === null ? (
        <div className="muted small">加载中…</div>
      ) : state.html ? (
        <div className="prose link-preview-body" dangerouslySetInnerHTML={{ __html: state.html }} />
      ) : (
        <div className="muted small">（空白页面）</div>
      )}
    </div>,
    document.body,
  )
}
