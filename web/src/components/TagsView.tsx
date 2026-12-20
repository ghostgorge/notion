import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type PageRef, type TagCount } from '../lib/api'
import { pageTitle, relativeTime } from '../lib/util'

interface TagTree {
  name: string
  full: string
  count: number
  children: TagTree[]
}

/** 把「项目/研发」式的层级标签组织成树 */
function buildTree(tags: TagCount[]): TagTree[] {
  const root: TagTree[] = []
  const index = new Map<string, TagTree>()
  for (const t of [...tags].sort((a, b) => a.name.localeCompare(b.name, 'zh'))) {
    const parts = t.name.split('/')
    let list = root
    parts.forEach((part, i) => {
      const full = parts.slice(0, i + 1).join('/')
      let node = index.get(full)
      if (!node) {
        node = { name: part, full, count: 0, children: [] }
        index.set(full, node)
        list.push(node)
      }
      if (i === parts.length - 1) node.count += t.count
      list = node.children
    })
  }
  return root
}

function TagItem({ node, active, depth }: { node: TagTree; active: string; depth: number }) {
  const navigate = useNavigate()
  return (
    <>
      <button className={`tag-row ${active === node.full ? 'active' : ''}`} style={{ paddingLeft: 10 + depth * 14 }} onClick={() => navigate(`/tags/${node.full}`)}>
        <span className="tag-chip">#{node.name}</span>
        {node.count > 0 && <span className="muted small">{node.count}</span>}
      </button>
      {node.children.map((c) => (
        <TagItem key={c.full} node={c} active={active} depth={depth + 1} />
      ))}
    </>
  )
}

/** 标签浏览（/tags 与 /tags/名称）：左侧标签树，右侧该标签（含子标签）下的页面 */
export default function TagsView() {
  const params = useParams()
  const active = decodeURIComponent(params['*'] ?? '').toLowerCase()
  const [tags, setTags] = useState<TagCount[] | null>(null)
  const [pages, setPages] = useState<PageRef[] | null>(null)

  useEffect(() => {
    api.tags().then(setTags).catch(() => setTags([]))
  }, [])
  useEffect(() => {
    setPages(null)
    if (active) api.tagPages(active).then(setPages).catch(() => setPages([]))
  }, [active])

  const tree = useMemo(() => buildTree(tags ?? []), [tags])

  return (
    <div className="page tags-page">
      <header className="page-bar">
        <nav className="breadcrumbs">
          <Link to="/tags">🏷 标签</Link>
          {active && (
            <>
              <span className="sep">/</span>
              <span className="current">#{active}</span>
            </>
          )}
        </nav>
      </header>
      <div className="tags-layout">
        <aside className="tags-list">
          {tags === null && <div className="muted small">加载中…</div>}
          {tags?.length === 0 && <div className="muted small tags-hint">还没有标签。在正文中输入「#名称」再按空格即可添加标签，例如 #周报、#项目/研发。</div>}
          {tree.map((n) => (
            <TagItem key={n.full} node={n} active={active} depth={0} />
          ))}
        </aside>
        <section className="tags-pages">
          {!active && <div className="muted">选择左侧的标签，查看带有该标签的页面。</div>}
          {active && pages === null && <div className="muted">加载中…</div>}
          {active && pages?.length === 0 && <div className="muted">没有页面带有 #{active}</div>}
          {pages?.map((p) => (
            <Link key={p.id} to={`/p/${p.id}`} className="ref-card" data-preview-id={p.id}>
              <span className="ref-title">
                {p.icon || '📄'} {pageTitle(p.title)}
              </span>
              {p.snippet && <span className="muted small ref-snippet">{p.snippet}</span>}
              <span className="muted small">{relativeTime(p.updated_at)}</span>
            </Link>
          ))}
        </section>
      </div>
    </div>
  )
}
