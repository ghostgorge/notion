import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { Outlet } from 'react-router-dom'
import Sidebar from './Sidebar'
import SearchDialog from './SearchDialog'
import TrashDialog from './TrashDialog'
import SettingsDialog from './SettingsDialog'
import TemplatesDialog from './TemplatesDialog'
import ImportDialog from './ImportDialog'
import NotificationsDialog from './NotificationsDialog'
import AskDialog from './AskDialog'

export type DialogName = 'search' | 'trash' | 'settings' | 'templates' | 'import' | 'notifications' | 'ask' | null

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

  const open = useCallback((d: DialogName, t?: NewTarget) => {
    setTarget(t ?? { parentId: null })
    setDialog(d)
  }, [])
  const close = useCallback(() => setDialog(null), [])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setDialog('search')
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <UIContext.Provider value={{ open }}>
      <div className={`app ${collapsed ? 'sidebar-collapsed' : ''}`}>
        <Sidebar open={open} onCollapse={() => setCollapsed(true)} />
        <main className="main">
          {collapsed && (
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
      </div>
    </UIContext.Provider>
  )
}
