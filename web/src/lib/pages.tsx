import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, type CreatePageBody, type Page, type User } from './api'
import { refStore } from './refs'

export interface TreeNode extends Page {
  children: TreeNode[]
}

interface PagesState {
  pages: Page[]
  tree: TreeNode[] // 团队空间
  privateTree: TreeNode[] // 私人
  sharedTree: TreeNode[] // 与我共享（上级页面不可见的页面）
  users: Map<string, User>
  byId: Map<string, Page>
  favorites: Page[]
  refresh: () => Promise<void>
  refreshFavorites: () => Promise<void>
  patchLocal: (id: string, patch: Partial<Page>) => void
  createPage: (parentId?: string | null, opts?: CreatePageBody) => Promise<Page>
}

const PagesContext = createContext<PagesState | null>(null)

function buildTree(pages: Page[]): { team: TreeNode[]; mine: TreeNode[]; shared: TreeNode[] } {
  const nodes = new Map<string, TreeNode>()
  pages.forEach((p) => nodes.set(p.id, { ...p, children: [] }))
  const team: TreeNode[] = []
  const mine: TreeNode[] = []
  const shared: TreeNode[] = []
  nodes.forEach((n) => {
    const parent = n.parent_id ? nodes.get(n.parent_id) : undefined
    if (parent) parent.children.push(n)
    else if (n.parent_id) shared.push(n)
    else if (n.is_private) mine.push(n)
    else team.push(n)
  })
  const sort = (list: TreeNode[]) => {
    list.sort((a, b) => a.position - b.position)
    list.forEach((n) => sort(n.children))
  }
  ;[team, mine, shared].forEach(sort)
  return { team, mine, shared }
}

export function PagesProvider({ children }: { children: ReactNode }) {
  const [pages, setPages] = useState<Page[]>([])
  const [favorites, setFavorites] = useState<Page[]>([])
  const [users, setUsers] = useState<User[]>([])

  const refresh = useCallback(async () => setPages(await api.pages()), [])
  const refreshFavorites = useCallback(async () => setFavorites(await api.favorites()), [])

  useEffect(() => {
    refresh().catch(() => {})
    refreshFavorites().catch(() => {})
    api.users().then(setUsers).catch(() => {})
    // 其他人的增删改会在切回窗口时同步过来
    const onFocus = () => {
      refresh().catch(() => {})
      refreshFavorites().catch(() => {})
      api.users().then(setUsers).catch(() => {})
    }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [refresh, refreshFavorites])

  const patchLocal = useCallback((id: string, patch: Partial<Page>) => {
    setPages((list) => list.map((p) => (p.id === id ? { ...p, ...patch } : p)))
    setFavorites((list) => list.map((p) => (p.id === id ? { ...p, ...patch } : p)))
  }, [])

  const createPage = useCallback(async (parentId?: string | null, opts?: CreatePageBody) => {
    const page = await api.createPage({ ...opts, parent_id: parentId ?? null })
    setPages((list) => [...list, page])
    return page
  }, [])

  useEffect(() => refStore.seed(pages), [pages])

  const value = useMemo(() => {
    const byId = new Map(pages.map((p) => [p.id, p]))
    const { team, mine, shared } = buildTree(pages)
    return {
      pages, tree: team, privateTree: mine, sharedTree: shared, byId, favorites,
      users: new Map(users.map((u) => [u.id, u])), refresh, refreshFavorites, patchLocal, createPage,
    }
  }, [pages, favorites, users, refresh, refreshFavorites, patchLocal, createPage])

  return <PagesContext.Provider value={value}>{children}</PagesContext.Provider>
}

export function usePages(): PagesState {
  const ctx = useContext(PagesContext)
  if (!ctx) throw new Error('usePages 必须在 PagesProvider 内使用')
  return ctx
}
