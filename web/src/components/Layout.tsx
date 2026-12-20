import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { Outlet, useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useRegisterCommands, type Command } from '../lib/commands'
import { usePages } from '../lib/pages'
import { prefsStore, usePrefs } from '../lib/prefs'
import CommandPalette from './CommandPalette'
import AppearanceDialog from './AppearanceDialog'
import LinkPreview from './LinkPreview'
import Sidebar from './Sidebar'
import SearchDialog from './SearchDialog'
import TrashDialog from './TrashDialog'
import SettingsDialog from './SettingsDialog'
import TemplatesDialog from './TemplatesDialog'
import ImportDialog from './ImportDialog'
import NotificationsDialog from './NotificationsDialog'
import AskDialog from './AskDialog'
import { OrgWatermark, SecurityGate } from './Security'

export type DialogName = 'search' | 'trash' | 'settings' | 'templates' | 'import' | 'notifications' | 'ask' | 'palette' | 'appearance' | null

/** 新建页面的位置：父页面，或团队空间 / 私人的顶层。 */
export interface NewTarget {
  parentId: string | null
  private?: boolean
}

interface UIState {
  open: (d: DialogName, target?: NewTarget) => void
}

const UIContext = createContext<UIState>({ open: () => {} })
export const useUI = () => useContext(UIContext)

export default function Layout() {
  const [dialog, setDialog] = useState<DialogName>(null)
  const [target, setTarget] = useState<NewTarget>({ parentId: null })
  const [collapsed, setCollapsed] = useState(false)
  const navigate = useNavigate()
  const prefs = usePrefs()
  const { config } = useAuth()
  const { refresh, createPage } = usePages()

  const open = useCallback((d: DialogName, t?: NewTarget) => {
    setTarget(t ?? { parentId: null })
    setDialog(d)
  }, [])
  const close = useCallback(() => setDialog(null), [])

  const openDaily = useCallback(async () => {
    try {
      const page = await api.dailyNote()
      await refresh()
      navigate(`/p/${page.id}`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '打开每日笔记失败')
    }
  }, [navigate, refresh])

  // 编辑器节点等非 React 代码通过事件请求跳转
  useEffect(() => {
    const onNav = (e: Event) => navigate((e as CustomEvent<string>).detail)
    window.addEventListener('weimian:navigate', onNav)
    return () => window.removeEventListener('weimian:navigate', onNav)
  }, [navigate])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey
      const key = e.key.toLowerCase()
      if (mod && !e.shiftKey && key === 'k') {
        e.preventDefault()
        setDialog('search')
      } else if (mod && e.shiftKey && key === 'p') {
        e.preventDefault()
        setDialog('palette')
      } else if (mod && e.shiftKey && key === 'g') {
        e.preventDefault()
        navigate('/graph')
      } else if (e.altKey && !mod && key === 'd') {
        e.preventDefault()
        openDaily()
      } else if (e.key === 'F8') {
        e.preventDefault()
        prefsStore.toggle('focus')
      } else if (e.key === 'F9') {
        e.preventDefault()
        prefsStore.toggle('typewriter')
      } else if (e.key === 'Escape' && prefsStore.get().focus && !document.querySelector('.modal')) {
        prefsStore.set({ focus: false })
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [navigate, openDaily])

  const commands = useMemo<Command[]>(() => {
    const list: Command[] = [
      { id: 'search', group: '导航', title: '搜索页面', keywords: 'ss search', shortcut: 'Ctrl K', run: () => setDialog('search') },
      { id: 'home', group: '导航', title: '回到首页', keywords: 'sy home', run: () => navigate('/') },
      { id: 'daily', group: '导航', title: '打开今日笔记', keywords: 'mrbj daily jr rj 日记', shortcut: 'Alt D', run: openDaily },
      { id: 'graph', group: '导航', title: '打开关系图谱', keywords: 'gxtp graph 图谱 链接', shortcut: 'Ctrl Shift G', run: () => navigate('/graph') },
      { id: 'tags', group: '导航', title: '浏览标签', keywords: 'bq tags', run: () => navigate('/tags') },
      { id: 'notifications', group: '导航', title: '查看通知', keywords: 'tz notification', run: () => setDialog('notifications') },
      { id: 'trash', group: '导航', title: '打开回收站', keywords: 'hsz trash', run: () => setDialog('trash') },
      { id: 'new-page', group: '新建', title: '新建页面', keywords: 'xj new page', run: async () => navigate(`/p/${(await createPage(null)).id}`) },
      { id: 'new-private', group: '新建', title: '新建私人页面', keywords: 'xj new private sr', run: async () => navigate(`/p/${(await createPage(null, { private: true })).id}`) },
      { id: 'new-db', group: '新建', title: '新建数据库', keywords: 'xj sjk database', run: async () => navigate(`/p/${(await createPage(null, { kind: 'database' })).id}`) },
      { id: 'templates', group: '新建', title: '从模板新建', keywords: 'mb template', run: () => setDialog('templates') },
      { id: 'import', group: '新建', title: '导入文件或 Markdown 库', keywords: 'dr import obsidian zip md', run: () => setDialog('import') },
      { id: 'focus', group: '写作', title: prefs.focus ? '退出专注模式' : '进入专注模式', keywords: 'zz focus', shortcut: 'F8', run: () => prefsStore.toggle('focus') },
      { id: 'typewriter', group: '写作', title: prefs.typewriter ? '关闭打字机模式' : '开启打字机模式', keywords: 'dzj typewriter', shortcut: 'F9', run: () => prefsStore.toggle('typewriter') },
      { id: 'wordcount', group: '写作', title: prefs.wordCount ? '隐藏字数统计' : '显示字数统计', keywords: 'zs word count', run: () => prefsStore.toggle('wordCount') },
      { id: 'theme', group: '外观', title: prefs.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题', keywords: 'zt theme dark light ys', run: () => prefsStore.set({ theme: prefs.theme === 'dark' ? 'light' : 'dark' }) },
      { id: 'appearance', group: '外观', title: '外观与写作设置', keywords: 'wg appearance font zt zh', run: () => setDialog('appearance') },
      { id: 'sidebar', group: '外观', title: collapsed ? '展开侧边栏' : '收起侧边栏', keywords: 'cbl sidebar', run: () => setCollapsed((v) => !v) },
      { id: 'settings', group: '设置', title: '设置与成员', keywords: 'sz settings', run: () => setDialog('settings') },
    ]
    if (config?.ai_enabled) list.push({ id: 'ask', group: '导航', title: '知识问答', keywords: 'ai wd ask', run: () => setDialog('ask') })
    return list
  }, [navigate, openDaily, createPage, prefs.focus, prefs.typewriter, prefs.wordCount, prefs.theme, collapsed, config?.ai_enabled])
  useRegisterCommands('global', commands)

  return (
    <UIContext.Provider value={{ open }}>
      <div className={`app ${collapsed || prefs.focus ? 'sidebar-collapsed' : ''}`}>
        <Sidebar open={open} onCollapse={() => setCollapsed(true)} onDaily={openDaily} />
        <main className="main">
          {prefs.focus && (
            <button className="btn small exit-focus" title="退出专注模式（F8 / Esc）" onClick={() => prefsStore.set({ focus: false })}>
              退出专注
            </button>
          )}
          {collapsed && !prefs.focus && (
            <button className="icon-btn expand-sidebar" title="展开侧边栏" onClick={() => setCollapsed(false)}>
              »
            </button>
          )}
          <Outlet />
        </main>
        {dialog === 'search' && <SearchDialog onClose={close} />}
        {dialog === 'trash' && <TrashDialog onClose={close} />}
        {dialog === 'settings' && <SettingsDialog onClose={close} />}
        {dialog === 'templates' && <TemplatesDialog target={target} onClose={close} />}
        {dialog === 'import' && <ImportDialog target={target} onClose={close} />}
        {dialog === 'notifications' && <NotificationsDialog onClose={close} />}
        {dialog === 'ask' && <AskDialog scopeId={target.parentId} onClose={close} />}
        {dialog === 'palette' && <CommandPalette onClose={close} />}
        {dialog === 'appearance' && <AppearanceDialog onClose={close} />}
        <LinkPreview />
        <OrgWatermark />
        <SecurityGate />
      </div>
    </UIContext.Provider>
  )
}
