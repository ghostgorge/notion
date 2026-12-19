import { useEffect, useState } from 'react'
import { Outlet } from 'react-router-dom'
import Sidebar from './Sidebar'
import SearchDialog from './SearchDialog'
import TrashDialog from './TrashDialog'
import SettingsDialog from './SettingsDialog'

export type DialogName = 'search' | 'trash' | 'settings' | null

export default function Layout() {
  const [dialog, setDialog] = useState<DialogName>(null)
  const [collapsed, setCollapsed] = useState(false)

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
    <div className={`app ${collapsed ? 'sidebar-collapsed' : ''}`}>
      <Sidebar open={setDialog} onCollapse={() => setCollapsed(true)} />
      <main className="main">
        {collapsed && (
          <button className="icon-btn expand-sidebar" title="展开侧边栏" onClick={() => setCollapsed(false)}>
            »
          </button>
        )}
        <Outlet />
      </main>
      {dialog === 'search' && <SearchDialog onClose={() => setDialog(null)} />}
      {dialog === 'trash' && <TrashDialog onClose={() => setDialog(null)} />}
      {dialog === 'settings' && <SettingsDialog onClose={() => setDialog(null)} />}
    </div>
  )
}
