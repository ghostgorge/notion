// 命令面板的命令注册表：全局命令由 Layout 注册，页面相关命令由 PageView 在打开页面时注册。
import { useEffect } from 'react'
import { createStore, useStore } from './store'

export interface Command {
  id: string
  title: string
  group: string
  keywords?: string
  shortcut?: string
  run: () => void
}

const store = createStore<{ sources: Record<string, Command[]> }>({ sources: {} })

export function useCommands(): Command[] {
  const { sources } = useStore(store)
  return Object.values(sources).flat()
}

/** 在组件存活期间注册一组命令（commands 变化时替换） */
export function useRegisterCommands(source: string, commands: Command[]) {
  useEffect(() => {
    store.set({ sources: { ...store.get().sources, [source]: commands } })
  }, [source, commands])
  useEffect(
    () => () => {
      const next = { ...store.get().sources }
      delete next[source]
      store.set({ sources: next })
    },
    [source],
  )
}

/** 简单的模糊匹配：按顺序包含查询中的每个字符即算命中，连续命中、靠前命中得分更高 */
export function fuzzyScore(text: string, query: string): number {
  const t = text.toLowerCase()
  const q = query.toLowerCase().replace(/\s+/g, '')
  if (!q) return 1
  const direct = t.indexOf(q)
  if (direct >= 0) return 100 - direct
  let score = 0
  let last = -1
  for (const ch of q) {
    const idx = t.indexOf(ch, last + 1)
    if (idx < 0) return 0
    score += idx === last + 1 ? 3 : 1
    last = idx
  }
  return score
}
