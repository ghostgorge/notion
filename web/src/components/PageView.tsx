import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, atLeast, download, LEVEL_NAMES, type PageDetail } from '../lib/api'
import { useAuth } from '../lib/auth'
import { usePages } from '../lib/pages'
import { initials, pageTitle, relativeTime } from '../lib/util'
import CollabEditor, { type Peer, type SyncStatus } from '../editor/CollabEditor'
import DatabaseView from '../database/DatabaseView'
import RowProperties from '../database/RowProperties'
import ShareDialog from './ShareDialog'
import CommentsPanel from './CommentsPanel'
import HistoryDialog from './HistoryDialog'
import AttachmentsDialog from './AttachmentsDialog'
import { useUI } from './Layout'

const ICONS = ['📄', '📝', '📌', '📅', '📊', '📈', '📁', '📚', '💡', '🎯', '🚀', '✅', '⭐', '🔥', '🧩', '🛠', '🏷', '💬', '📣', '🔒', '🧪', '🗂', '🌐', '🏢']

const STATUS_TEXT: Record<SyncStatus, string> = { connecting: '连接中', connected: '已同步', disconnected: '离线（重连中）' }

export default function PageView() {
  const { pageId } = useParams<{ pageId: string }>()
  const { user, config } = useAuth()
  const { byId, patchLocal, refresh, refreshFavorites } = usePages()
  const navigate = useNavigate()
  const { open: openUI } = useUI()
  const [detail, setDetail] = useState<PageDetail | null>(null)
  const [error, setError] = useState('')
  const [title, setTitle] = useState('')
  const [status, setStatus] = useState<SyncStatus>('connecting')
  const [peers, setPeers] = useState<Peer[]>([])
  const [iconPicker, setIconPicker] = useState(false)
  const [menu, setMenu] = useState(false)
  const [summary, setSummary] = useState<{ loading: boolean; text: string } | null>(null)
  const [params, setParams] = useSearchParams()
  const [panel, setPanel] = useState<'share' | 'history' | 'files' | null>(null)
  const showComments = params.get('comments') === '1'
  const setShowComments = (on: boolean) => {
    const next = new URLSearchParams(params)
    if (on) next.set('comments', '1')
    else next.delete('comments')
    setParams(next, { replace: true })
  }
  const saveTimer = useRef<number | undefined>(undefined)
  const titleRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (!pageId) return
    setDetail(null)
    setError('')
    setSummary(null)
    setPeers([])
    api
      .page(pageId)
      .then((d) => {
        setDetail(d)
        setTitle(d.title)
        if (!d.title) setTimeout(() => titleRef.current?.focus(), 50)
      })
      .catch((err) => setError(err instanceof Error ? err.message : '加载失败'))
  }, [pageId])

  // 自适应标题高度
  useEffect(() => {
    const el = titleRef.current
    if (el) {
      el.style.height = 'auto'
      el.style.height = `${el.scrollHeight}px`
    }
  }, [title, detail])

  // 标题被其他人修改后（切回窗口时刷新了页面树），同步到输入框
  const treeTitle = pageId ? byId.get(pageId)?.title : undefined
  useEffect(() => {
    if (treeTitle !== undefined && document.activeElement !== titleRef.current) setTitle(treeTitle)
  }, [treeTitle])

  const onStatus = useCallback((s: SyncStatus) => setStatus(s), [])
  const onPeers = useCallback((p: Peer[]) => setPeers(p), [])
  const reload = useCallback(() => {
    if (pageId) api.page(pageId).then(setDetail).catch(() => {})
  }, [pageId])

  if (error) {
    return (
      <div className="page-missing">
        <h2>{error}</h2>
        <button className="btn" onClick={() => navigate('/')}>
          返回首页
        </button>
      </div>
    )
  }
  if (!detail || !pageId) return <div className="splash">加载中…</div>

  const canEdit = atLeast(detail.my_level, 'edit')
  const isDb = detail.kind === 'database'
  const isRow = detail.kind === 'row'

  const changeTitle = (value: string) => {
    setTitle(value)
    patchLocal(pageId, { title: value })
    window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(() => {
      api.updatePage(pageId, { title: value }).catch((err) => alert(err instanceof Error ? err.message : '保存失败'))
    }, 400)
  }

  const setIcon = async (icon: string | null) => {
    setIconPicker(false)
    setDetail({ ...detail, icon })
    patchLocal(pageId, { icon })
    await api.updatePage(pageId, { icon })
  }

  const toggleFavorite = async () => {
    const next = !detail.is_favorite
    setDetail({ ...detail, is_favorite: next })
    await api.favorite(pageId, next)
    refreshFavorites()
  }

  const trash = async () => {
    setMenu(false)
    if (!confirm(`将「${pageTitle(title)}」及其子页面移入回收站？`)) return
    await api.trashPage(pageId)
    await Promise.all([refresh(), refreshFavorites()])
    navigate(detail.parent_id ? `/p/${detail.parent_id}` : '/')
  }

  const toggleTemplate = async () => {
    setMenu(false)
    const next = !detail.is_template
    await api.updatePage(pageId, { is_template: next })
    setDetail({ ...detail, is_template: next })
    alert(next ? '已设为模板，可在「新建 → 从模板新建」中使用' : '已取消模板')
  }

  const exportAs = (format: 'md' | 'html' | 'docx' | 'pdf') => {
    setMenu(false)
    if (format === 'pdf') {
      // 使用浏览器打印（选择「另存为 PDF」），打印样式只保留正文
      window.print()
      return
    }
    download(`/api/pages/${pageId}/export?format=${format}`)
  }

  const summarize = async () => {
    setMenu(false)
    setSummary({ loading: true, text: '' })
    try {
      const res = await api.summarize(pageId)
      setSummary({ loading: false, text: res.content })
    } catch (err) {
      setSummary({ loading: false, text: err instanceof Error ? err.message : '生成失败' })
    }
  }

  return (
    <div className="page">
      <header className="page-bar">
        <nav className="breadcrumbs">
          {detail.breadcrumbs.map((c) => (
            <span key={c.id}>
              <Link to={`/p/${c.id}`}>
                {c.icon && <span>{c.icon} </span>}
                {pageTitle(byId.get(c.id)?.title ?? c.title)}
              </Link>
              <span className="sep">/</span>
            </span>
          ))}
          <span className="current">{pageTitle(title)}</span>
        </nav>
        <div className="page-bar-right">
          {!isDb && (
            <span className={`sync sync-${status}`} title={STATUS_TEXT[status]}>
              <i />
              {STATUS_TEXT[status]}
            </span>
          )}
          <div className="peers">
            {peers.slice(0, 5).map((p) => (
              <span key={p.clientId} className="avatar small" style={{ background: p.color }} title={`${p.name} 正在编辑`}>
                {initials(p.name)}
              </span>
            ))}
            {peers.length > 5 && <span className="avatar small more">+{peers.length - 5}</span>}
          </div>
          {!canEdit && <span className="tag readonly-tag">{LEVEL_NAMES[detail.my_level]}</span>}
          <span className="muted small">编辑于 {relativeTime(byId.get(pageId)?.updated_at ?? detail.updated_at)}</span>
          <button className="btn small" onClick={() => setPanel('share')}>
            共享
          </button>
          {!isDb && (
            <button className="icon-btn" title="附件与识别结果" onClick={() => setPanel('files')}>
              📎
            </button>
          )}
          {!isDb && (
            <button className={`icon-btn ${showComments ? 'on' : ''}`} title="评论" onClick={() => setShowComments(!showComments)}>
              💬
            </button>
          )}
          <button className={`icon-btn ${detail.is_favorite ? 'starred' : ''}`} title={detail.is_favorite ? '取消收藏' : '收藏'} onClick={toggleFavorite}>
            {detail.is_favorite ? '★' : '☆'}
          </button>
          <div className="menu-anchor">
            <button className="icon-btn" title="更多" onClick={() => setMenu((v) => !v)}>
              ⋯
            </button>
            {menu && (
              <div className="popover page-menu" onMouseLeave={() => setMenu(false)}>
                {config?.ai_enabled && !isDb && <button onClick={summarize}>✨ AI 生成摘要</button>}
                {config?.ai_enabled && (
                  <button onClick={() => { setMenu(false); openUI('ask', { parentId: pageId }) }}>💬 就本页及子页面提问</button>
                )}
                {!isDb && <button onClick={() => { setMenu(false); setPanel('history') }}>🕘 历史版本</button>}
                {!isDb && (
                  <>
                    <div className="pop-divider" />
                    <button onClick={() => exportAs('md')}>导出 Markdown</button>
                    <button onClick={() => exportAs('docx')}>导出 Word</button>
                    <button onClick={() => exportAs('html')}>导出 HTML</button>
                    <button onClick={() => exportAs('pdf')}>打印 / 导出 PDF</button>
                  </>
                )}
                {isDb && (
                  <>
                    <div className="pop-divider" />
                    <button onClick={() => { setMenu(false); download(`/api/databases/${pageId}/export?format=xlsx`) }}>导出 Excel</button>
                    <button onClick={() => { setMenu(false); download(`/api/databases/${pageId}/export?format=csv`) }}>导出 CSV</button>
                  </>
                )}
                <div className="pop-divider" />
                {canEdit && !isRow && <button onClick={toggleTemplate}>{detail.is_template ? '取消模板' : '🧩 设为模板'}</button>}
                <button
                  onClick={() => {
                    navigator.clipboard?.writeText(location.href)
                    setMenu(false)
                  }}
                >
                  复制页面链接
                </button>
                {canEdit && (
                  <button className="danger" onClick={trash}>
                    移入回收站
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </header>

      <div className={`page-layout ${showComments && !isDb ? 'with-comments' : ''}`}>
      <div className={`page-body ${isDb ? 'wide' : ''}`}>
        <div className="page-head">
          <div className="menu-anchor">
            {detail.icon ? (
              <button className="page-icon" disabled={!canEdit} onClick={() => setIconPicker((v) => !v)}>
                {detail.icon}
              </button>
            ) : (
              canEdit && (
                <button className="add-icon muted" onClick={() => setIconPicker((v) => !v)}>
                  ☺ 添加图标
                </button>
              )
            )}
            {iconPicker && (
              <div className="popover icon-picker" onMouseLeave={() => setIconPicker(false)}>
                {ICONS.map((i) => (
                  <button key={i} onClick={() => setIcon(i)}>
                    {i}
                  </button>
                ))}
                {detail.icon && (
                  <button className="remove-icon" onClick={() => setIcon(null)}>
                    移除
                  </button>
                )}
              </div>
            )}
          </div>
          <textarea
            ref={titleRef}
            className="page-title"
            placeholder="无标题"
            rows={1}
            value={title}
            readOnly={!canEdit}
            maxLength={500}
            onChange={(e) => changeTitle(e.target.value.replace(/\n/g, ''))}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                ;(document.querySelector('.prose') as HTMLElement | null)?.focus()
              }
            }}
          />
        </div>

        {summary && (
          <div className="ai-summary">
            <div className="ai-summary-head">
              <span>✨ AI 摘要</span>
              <button className="icon-btn tiny" onClick={() => setSummary(null)}>
                ✕
              </button>
            </div>
            {summary.loading ? <div className="muted">正在生成…</div> : <div className="ai-summary-text">{summary.text}</div>}
          </div>
        )}

        {isRow && detail.parent_id && (
          <RowProperties
            rowId={pageId}
            databaseId={detail.parent_id}
            onTitle={(t) => setTitle(t)}
          />
        )}

        {isDb ? (
          <DatabaseView key={pageId} databaseId={pageId} />
        ) : (
          <CollabEditor
            key={pageId}
            pageId={pageId}
            user={user!}
            readOnly={!canEdit}
            aiEnabled={!!config?.ai_enabled}
            pageTitle={title}
            maxUploadMb={config?.max_upload_mb ?? 200}
            onStatus={onStatus}
            onPeers={onPeers}
          />
        )}
      </div>
      {showComments && !isDb && <CommentsPanel pageId={pageId} level={detail.my_level} onClose={() => setShowComments(false)} />}
      </div>
      {panel === 'share' && (
        <ShareDialog
          pageId={pageId}
          onClose={() => setPanel(null)}
          onChanged={() => {
            reload()
            refresh()
          }}
        />
      )}
      {panel === 'files' && <AttachmentsDialog pageId={pageId} canEdit={canEdit} onClose={() => setPanel(null)} />}
      {panel === 'history' && (
        <HistoryDialog
          pageId={pageId}
          level={detail.my_level}
          onClose={() => {
            setPanel(null)
            reload()
          }}
        />
      )}
    </div>
  )
}
