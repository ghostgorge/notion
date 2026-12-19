import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, type Page } from './api'

export interface TreeNode extends Page {
  children: TreeNode[]
}

interface PagesState {
  pages: Page[]
  tree: TreeNode[]
  byId: Map<string, Page>
  favorites: Page[]
  refresh: () => Promise<void>
  refreshFavorites: () => Promise<void>
  patchLocal: (id: string, patch: Partial<Page>) => void
  createPage: (parentId?: string | null) => Promise<Page>
}

const PagesContext = createContext<PagesState | null>(null)

function buildTree(pages: Page[]): TreeNode[] {
  const nodes = new Map<string, TreeNode>()
  pages.forEach((p) => nodes.set(p.id, { ...p, children: [] }))
  const roots: TreeNode[] = []
  nodes.forEach((n) => {
    const parent = n.parent_id ? nodes.get(n.parent_id) : undefined
    if (parent) parent.children.push(n)
    else roots.push(n)
  })
  const sort = (list: TreeNode[]) => {
    list.sort((a, b) => a.position - b.position)
    list.forEach((n) => sort(n.children))
  }
  sort(roots)
  return roots
}

export function PagesProvider({ children }: { children: ReactNode }) {
  const [pages, setPages] = useState<Page[]>([])
  const [favorites, setFavorites] = useState<Page[]>([])

  const refresh = useCallback(async () => setPages(await api.pages()), [])
  const refreshFavorites = useCallback(async () => setFavorites(await api.favorites()), [])

  useEffect(() => {
    refresh().catch(() => {})
    refreshFavorites().catch(() => {})
    // 其他人的增删改会在切回窗口时同步过来
    const onFocus = () => {
      refresh().catch(() => {})
      refreshFavorites().catch(() => {})
    }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [refresh, refreshFavorites])

  const patchLocal = useCallback((id: string, patch: Partial<Page>) => {
    setPages((list) => list.map((p) => (p.id === id ? { ...p, ...patch } : p)))
    setFavorites((list) => list.map((p) => (p.id === id ? { ...p, ...patch } : p)))
  }, [])

  const createPage = useCallback(async (parentId?: string | null) => {
    const page = await api.createPage({ parent_id: parentId ?? null })
    setPages((list) => [...list, page])
    return page
  }, [])

  const value = useMemo(() => {
    const byId = new Map(pages.map((p) => [p.id, p]))
    return { pages, tree: buildTree(pages), byId, favorites, refresh, refreshFavorites, patchLocal, createPage }
  }, [pages, favorites, refresh, refreshFavorites, patchLocal, createPage])

  return <PagesContext.Provider value={value}>{children}</PagesContext.Provider>
}

export function usePages(): PagesState {
  const ctx = useContext(PagesContext)
  if (!ctx) throw new Error('usePages 必须在 PagesProvider 内使用')
  return ctx
}
