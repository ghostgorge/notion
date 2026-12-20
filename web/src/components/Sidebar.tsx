import { useEffect, useState, type DragEvent } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { usePages, type TreeNode } from '../lib/pages'
import { colorFor, initials, pageTitle } from '../lib/util'
import Logo from './Logo'
import { Chevron } from './Icons'
import type { DialogName, NewTarget } from './Layout'
import NewMenu from './NewMenu'

export const pageIcon = (p: { icon: string | null; kind?: string }) => p.icon || (p.kind === 'database' ? '🗃' : '📄')

type DropMode = 'before' | 'after' | 'inside'

type Open = (d: DialogName, t?: NewTarget) => void

export default function Sidebar({ open, onCollapse, onDaily }: { open: Open; onCollapse: () => void; onDaily: () => void }) {
  const { user, logout, config } = useAuth()
  const { tree, privateTree, sharedTree, favorites, refresh } = usePages()
  const [dragId, setDragId] = useState<string | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const [newMenu, setNewMenu] = useState<'team' | 'private' | 'bottom' | null>(null)
  const [unread, setUnread] = useState(0)

  useEffect(() => {
    const load = () => api.unreadCount().then((r) => setUnread(r.count)).catch(() => {})
    load()
    const timer = window.setInterval(load, 30000)
    window.addEventListener('focus', load)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', load)
    }
  }, [])

  const drop = async (target: TreeNode, siblings: TreeNode[], mode: DropMode) => {
    if (!dragId || dragId === target.id) return
    try {
      if (mode === 'inside') await api.movePage(dragId, { parent_id: target.id })
      else if (mode === 'before') await api.movePage(dragId, { parent_id: target.parent_id, before_id: target.id })
      else {
        const idx = siblings.findIndex((s) => s.id === target.id)
        const next = siblings.slice(idx + 1).find((s) => s.id !== dragId)
        await api.movePage(dragId, { parent_id: target.parent_id, before_id: next?.id ?? null })
      }
      await refresh()
    } catch (err) {
      alert(err instanceof Error ? err.message : '移动失败')
    } finally {
      setDragId(null)
    }
  }

  return (
    <aside className="sidebar">
      <div className="sidebar-head">
        <button className="workspace" onClick={() => setMenuOpen((v) => !v)}>
          <Logo size={22} />
          <span className="workspace-name">{config?.app_name ?? '位面'}</span>
          <span className="caret">▾</span>
        </button>
        <button className="icon-btn" title="收起侧边栏" onClick={onCollapse}>
          «
        </button>
        {menuOpen && (
          <div className="popover user-menu" onMouseLeave={() => setMenuOpen(false)}>
            <div className="user-menu-me">
              <span className="avatar" style={{ background: colorFor(user!.id) }}>
                {initials(user!.name)}
              </span>
              <div>
                <div>{user!.name}</div>
                <div className="muted small">{user!.email}</div>
              </div>
            </div>
            <button onClick={() => { setMenuOpen(false); open('settings') }}>设置与成员</button>
            <button onClick={() => { setMenuOpen(false); open('appearance') }}>外观与写作</button>
            <button onClick={() => { setMenuOpen(false); open('palette') }}>命令面板<kbd>Ctrl Shift P</kbd></button>
            <button onClick={logout}>退出登录</button>
          </div>
        )}
      </div>

      <nav className="sidebar-actions">
        <button onClick={() => open('search')}>
          <span className="nav-icon">⌕</span>搜索<kbd>Ctrl K</kbd>
        </button>
        <HomeButton />
        <button onClick={onDaily} title="打开（或创建）今天的笔记，Alt + D">
          <span className="nav-icon">📅</span>今日笔记
        </button>
        <NavButton path="/graph" icon="🕸" label="关系图谱" />
        <NavButton path="/tags" icon="🏷" label="标签" />
        {config?.ai_enabled && (
          <button onClick={() => open('ask')}>
            <span className="nav-icon">✨</span>知识问答
          </button>
        )}
        <button
          onClick={() => {
            setUnread(0)
            open('notifications')
          }}
        >
          <span className="nav-icon">🔔</span>通知{unread > 0 && <span className="badge">{unread > 99 ? '99+' : unread}</span>}
        </button>
        <button onClick={() => open('trash')}>
          <span className="nav-icon">🗑</span>回收站
        </button>
      </nav>

      <div className="sidebar-scroll">
        {favorites.length > 0 && (
          <section>
            <div className="section-title">收藏</div>
            {favorites.map((p) => (
              <FavoriteItem key={p.id} id={p.id} icon={pageIcon(p)} title={p.title} />
            ))}
          </section>
        )}
        <section>
          <div className="section-title menu-anchor">
            团队空间
            <button className="icon-btn tiny" title="在团队空间新建" onClick={() => setNewMenu('team')}>
              ＋
            </button>
            {newMenu === 'team' && <NewMenu target={{ parentId: null }} open={open} onClose={() => setNewMenu(null)} className="section-new-menu" />}
          </div>
          {tree.length === 0 && <div className="muted small tree-empty">暂无页面</div>}
          {tree.map((node) => (
            <TreeItem key={node.id} node={node} siblings={tree} depth={0} dragId={dragId} setDragId={setDragId} onDrop={drop} open={open} />
          ))}
        </section>
        {sharedTree.length > 0 && (
          <section>
            <div className="section-title">与我共享</div>
            {sharedTree.map((node) => (
              <TreeItem key={node.id} node={node} siblings={sharedTree} depth={0} dragId={dragId} setDragId={setDragId} onDrop={drop} open={open} />
            ))}
          </section>
        )}
        <section>
          <div className="section-title menu-anchor">
            私人
            <button className="icon-btn tiny" title="新建仅自己可见的页面" onClick={() => setNewMenu('private')}>
              ＋
            </button>
            {newMenu === 'private' && (
              <NewMenu target={{ parentId: null, private: true }} open={open} onClose={() => setNewMenu(null)} className="section-new-menu" />
            )}
          </div>
          {privateTree.length === 0 && <div className="muted small tree-empty">仅自己可见的页面会显示在这里</div>}
          {privateTree.map((node) => (
            <TreeItem key={node.id} node={node} siblings={privateTree} depth={0} dragId={dragId} setDragId={setDragId} onDrop={drop} open={open} />
          ))}
        </section>
      </div>
      <div className="menu-anchor">
        {newMenu === 'bottom' && <NewMenu target={{ parentId: null }} open={open} onClose={() => setNewMenu(null)} className="bottom-new-menu" />}
        <button className="sidebar-new" onClick={() => setNewMenu(newMenu === 'bottom' ? null : 'bottom')}>
          ＋ 新建
        </button>
      </div>
    </aside>
  )
}

function HomeButton() {
  const navigate = useNavigate()
  return (
    <button onClick={() => navigate('/')}>
      <span className="nav-icon">⌂</span>首页
    </button>
  )
}

function NavButton({ path, icon, label }: { path: string; icon: string; label: string }) {
  const navigate = useNavigate()
  return (
    <button onClick={() => navigate(path)}>
      <span className="nav-icon">{icon}</span>
      {label}
    </button>
  )
}

function FavoriteItem({ id, icon, title }: { id: string; icon: string | null; title: string }) {
  const navigate = useNavigate()
  const { pageId } = useParams()
  return (
    <div className={`tree-row ${pageId === id ? 'active' : ''}`} style={{ paddingLeft: 8 }} onClick={() => navigate(`/p/${id}`)}>
      <span className="tree-toggle placeholder" />
      <span className="tree-icon">{icon || '📄'}</span>
      <span className="tree-title">{pageTitle(title)}</span>
    </div>
  )
}

interface TreeItemProps {
  node: TreeNode
  siblings: TreeNode[]
  depth: number
  dragId: string | null
  setDragId: (id: string | null) => void
  onDrop: (target: TreeNode, siblings: TreeNode[], mode: DropMode) => void
  open: Open
}

function TreeItem({ node, siblings, depth, dragId, setDragId, onDrop, open }: TreeItemProps) {
  const navigate = useNavigate()
  const { pageId } = useParams()
  const [adding, setAdding] = useState(false)
  const isDoc = node.kind === 'doc'
  const canEdit = node.my_level === 'edit' || node.my_level === 'full'
  const storageKey = `weimian.expanded.${node.id}`
  const [expanded, setExpanded] = useState(() => localStorage.getItem(storageKey) === '1')
  const [dropMode, setDropMode] = useState<DropMode | null>(null)

  const toggle = (value: boolean) => {
    setExpanded(value)
    localStorage.setItem(storageKey, value ? '1' : '0')
  }

  const modeFor = (e: DragEvent<HTMLDivElement>): DropMode => {
    const rect = e.currentTarget.getBoundingClientRect()
    const y = (e.clientY - rect.top) / rect.height
    return y < 0.25 ? 'before' : y > 0.75 ? 'after' : 'inside'
  }

  return (
    <>
      <div
        className={`tree-row ${pageId === node.id ? 'active' : ''} ${dropMode ? `drop-${dropMode}` : ''} ${dragId === node.id ? 'dragging' : ''}`}
        style={{ paddingLeft: 8 + depth * 14 }}
        draggable
        onDragStart={(e) => {
          e.dataTransfer.effectAllowed = 'move'
          setDragId(node.id)
        }}
        onDragEnd={() => setDragId(null)}
        onDragOver={(e) => {
          if (!dragId || dragId === node.id) return
          e.preventDefault()
          const mode = modeFor(e)
          setDropMode(mode === 'inside' && !isDoc ? 'after' : mode)
        }}
        onDragLeave={() => setDropMode(null)}
        onDrop={(e) => {
          e.preventDefault()
          let mode = modeFor(e)
          if (mode === 'inside' && !isDoc) mode = 'after'
          setDropMode(null)
          if (mode === 'inside') toggle(true)
          onDrop(node, siblings, mode)
        }}
        onClick={() => navigate(`/p/${node.id}`)}
      >
        <button
          className={`tree-toggle ${node.children.length ? '' : 'empty'} ${isDoc ? '' : 'placeholder'}`}
          onClick={(e) => {
            e.stopPropagation()
            toggle(!expanded)
          }}
        >
          <Chevron open={expanded} />
        </button>
        <span className="tree-icon">{pageIcon(node)}</span>
        <span className="tree-title">{pageTitle(node.title)}</span>
        {node.share_mode === 'custom' && !node.is_private && <span className="tree-lock" title="已设置单独的访问权限">🔒</span>}
        {isDoc && canEdit && (
          <span className="menu-anchor">
            <button
              className="icon-btn tiny tree-add"
              title="添加子页面"
              onClick={(e) => {
                e.stopPropagation()
                setAdding((v) => !v)
              }}
            >
              ＋
            </button>
            {adding && (
              <NewMenu
                target={{ parentId: node.id }}
                open={open}
                onClose={() => {
                  setAdding(false)
                  toggle(true)
                }}
                className="tree-new-menu"
              />
            )}
          </span>
        )}
      </div>
      {expanded && isDoc &&
        (node.children.length ? (
          node.children.map((child) => (
            <TreeItem
              key={child.id}
              node={child}
              siblings={node.children}
              depth={depth + 1}
              dragId={dragId}
              setDragId={setDragId}
              onDrop={onDrop}
              open={open}
            />
          ))
        ) : (
          <div className="muted small tree-empty" style={{ paddingLeft: 30 + depth * 14 }}>
            没有子页面
          </div>
        ))}
    </>
  )
}
