// 页面链接显示所需的标题缓存：编辑器里的 [[链接]] 始终显示目标页面的最新标题。
// 页面树里已有的页面直接使用；不在树里的（例如他人链接到的页面）批量向后端查询，无权查看的显示为「无法访问」。
import { api } from './api'

export interface RefInfo {
  title: string
  icon: string | null
  kind: string
}

type Listener = () => void
const cache = new Map<string, RefInfo | null>()
const listeners = new Set<Listener>()
let pending = new Set<string>()
let timer: number | undefined

function emit() {
  listeners.forEach((l) => l())
}

function flush() {
  timer = undefined
  const ids = Array.from(pending).slice(0, 500)
  pending = new Set(Array.from(pending).slice(500))
  if (pending.size) timer = window.setTimeout(flush, 50)
  if (!ids.length) return
  api
    .resolveLinks(ids)
    .then((found) => {
      ids.forEach((id) => cache.set(id, found[id] ?? null))
      emit()
    })
    .catch(() => {})
}

export const refStore = {
  /** 返回已知信息；undefined 表示尚在查询，null 表示页面不存在或无权访问 */
  get(id: string): RefInfo | null | undefined {
    if (!cache.has(id) && !pending.has(id)) {
      pending.add(id)
      if (timer === undefined) timer = window.setTimeout(flush, 30)
    }
    return cache.get(id)
  },
  seed(pages: { id: string; title: string; icon: string | null; kind: string }[]) {
    let changed = false
    for (const p of pages) {
      const old = cache.get(p.id)
      if (!old || old.title !== p.title || old.icon !== p.icon) {
        cache.set(p.id, { title: p.title, icon: p.icon, kind: p.kind })
        changed = true
      }
    }
    if (changed) emit()
  },
  subscribe(l: Listener) {
    listeners.add(l)
    return () => {
      listeners.delete(l)
    }
  },
}

/** 在应用内跳转（供编辑器节点等非 React 代码使用，由 Layout 监听） */
export function navigateTo(path: string) {
  window.dispatchEvent(new CustomEvent('weimian:navigate', { detail: path }))
}
