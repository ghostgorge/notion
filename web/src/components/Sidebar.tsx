import { useState, type DragEvent } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { usePages, type TreeNode } from '../lib/pages'
import { colorFor, initials, pageTitle } from '../lib/util'
import Logo from './Logo'
import { Chevron } from './Icons'
import type { DialogName } from './Layout'

type DropMode = 'before' | 'after' | 'inside'

export default function Sidebar({ open, onCollapse }: { open: (d: DialogName) => void; onCollapse: () => void }) {
  const { user, logout, config } = useAuth()
  const { tree, favorites, createPage, refresh } = usePages()
  const navigate = useNavigate()
  const [dragId, setDragId] = useState<string | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)

  const newRoot = async () => {
    const p = await createPage(null)
    navigate(`/p/${p.id}`)
  }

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
            <button onClick={logout}>退出登录</button>
          </div>
        )}
      </div>

      <nav className="sidebar-actions">
        <button onClick={() => open('search')}>
          <span className="nav-icon">⌕</span>搜索<kbd>Ctrl K</kbd>
        </button>
        <button onClick={() => navigate('/')}>
          <span className="nav-icon">⌂</span>首页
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
              <FavoriteItem key={p.id} id={p.id} icon={p.icon} title={p.title} />
            ))}
          </section>
        )}
        <section>
          <div className="section-title">
            团队空间
            <button className="icon-btn tiny" title="新建页面" onClick={newRoot}>
              ＋
            </button>
          </div>
          {tree.length === 0 && <div className="muted small tree-empty">暂无页面</div>}
          {tree.map((node) => (
            <TreeItem
              key={node.id}
              node={node}
              siblings={tree}
              depth={0}
              dragId={dragId}
              setDragId={setDragId}
              onDrop={drop}
            />
          ))}
        </section>
      </div>
      <button className="sidebar-new" onClick={newRoot}>
        ＋ 新建页面
      </button>
    </aside>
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
}

function TreeItem({ node, siblings, depth, dragId, setDragId, onDrop }: TreeItemProps) {
  const navigate = useNavigate()
  const { pageId } = useParams()
  const { createPage } = usePages()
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
          setDropMode(modeFor(e))
        }}
        onDragLeave={() => setDropMode(null)}
        onDrop={(e) => {
          e.preventDefault()
          const mode = modeFor(e)
          setDropMode(null)
          if (mode === 'inside') toggle(true)
          onDrop(node, siblings, mode)
        }}
        onClick={() => navigate(`/p/${node.id}`)}
      >
        <button
          className={`tree-toggle ${node.children.length ? '' : 'empty'}`}
          onClick={(e) => {
            e.stopPropagation()
            toggle(!expanded)
          }}
        >
          <Chevron open={expanded} />
        </button>
        <span className="tree-icon">{node.icon || '📄'}</span>
        <span className="tree-title">{pageTitle(node.title)}</span>
        <button
          className="icon-btn tiny tree-add"
          title="添加子页面"
          onClick={async (e) => {
            e.stopPropagation()
            const p = await createPage(node.id)
            toggle(true)
            navigate(`/p/${p.id}`)
          }}
        >
          ＋
        </button>
      </div>
      {expanded &&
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
