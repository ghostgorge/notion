import { useEffect, useRef, useState } from 'react'
import { api, atLeast, type Comment, type Level } from '../lib/api'
import { useAuth } from '../lib/auth'
import { usePages } from '../lib/pages'
import { colorFor, initials, relativeTime } from '../lib/util'

/** 页面评论：讨论串、@提及成员、回复、标记解决。 */
export default function CommentsPanel({ pageId, level, onClose }: { pageId: string; level: Level; onClose: () => void }) {
  const [items, setItems] = useState<Comment[] | null>(null)
  const [showResolved, setShowResolved] = useState(false)
  const canComment = atLeast(level, 'comment')

  const load = () => api.comments(pageId).then(setItems)
  useEffect(() => {
    load()
    const timer = window.setInterval(() => !document.hidden && load(), 15000)
    return () => window.clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageId])

  const roots = (items ?? []).filter((c) => !c.parent_id)
  const open = roots.filter((c) => !c.resolved_at)
  const resolved = roots.filter((c) => c.resolved_at)
  const replies = (id: string) => (items ?? []).filter((c) => c.parent_id === id)

  return (
    <aside className="comments-panel">
      <div className="comments-head">
        <strong>评论</strong>
        <button className="icon-btn tiny" onClick={onClose}>
          ✕
        </button>
      </div>
      {canComment && <Composer pageId={pageId} onSent={load} placeholder="发表评论，输入 @ 提及成员" />}
      {items === null && <div className="muted small">加载中…</div>}
      {items && open.length === 0 && <div className="muted small comments-empty">暂无讨论</div>}
      {open.map((c) => (
        <Thread key={c.id} root={c} replies={replies(c.id)} pageId={pageId} canComment={canComment} level={level} onChange={load} />
      ))}
      {resolved.length > 0 && (
        <button className="btn small resolved-toggle" onClick={() => setShowResolved((v) => !v)}>
          {showResolved ? '隐藏' : '显示'}已解决的讨论（{resolved.length}）
        </button>
      )}
      {showResolved &&
        resolved.map((c) => <Thread key={c.id} root={c} replies={replies(c.id)} pageId={pageId} canComment={canComment} level={level} onChange={load} />)}
    </aside>
  )
}

function Thread({
  root, replies, pageId, canComment, level, onChange,
}: { root: Comment; replies: Comment[]; pageId: string; canComment: boolean; level: Level; onChange: () => void }) {
  const [replying, setReplying] = useState(false)
  return (
    <div className={`thread ${root.resolved_at ? 'resolved' : ''}`}>
      <CommentItem c={root} level={level} onChange={onChange} isRoot />
      {replies.map((r) => (
        <CommentItem key={r.id} c={r} level={level} onChange={onChange} />
      ))}
      {canComment &&
        (replying ? (
          <Composer pageId={pageId} parentId={root.id} onSent={() => { setReplying(false); onChange() }} placeholder="回复…" autoFocus />
        ) : (
          <button className="link-btn small" onClick={() => setReplying(true)}>
            回复
          </button>
        ))}
    </div>
  )
}

function CommentItem({ c, level, onChange, isRoot = false }: { c: Comment; level: Level; onChange: () => void; isRoot?: boolean }) {
  const { user } = useAuth()
  const { users } = usePages()
  const author = c.user_id ? users.get(c.user_id) : undefined
  const mine = c.user_id === user?.id
  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn()
      onChange()
    } catch (err) {
      alert(err instanceof Error ? err.message : '操作失败')
    }
  }
  return (
    <div className="comment">
      <div className="comment-head">
        <span className="avatar mini" style={{ background: colorFor(c.user_id ?? '') }}>
          {initials(author?.name ?? '?')}
        </span>
        <b>{author?.name ?? '（已删除）'}</b>
        <span className="muted small">{relativeTime(c.created_at)}</span>
        <span className="comment-actions">
          {isRoot && atLeast(level, 'comment') && (
            <button title={c.resolved_at ? '重新打开' : '标记为已解决'} onClick={() => act(() => api.updateComment(c.id, { resolved: !c.resolved_at }))}>
              {c.resolved_at ? '↺' : '✓'}
            </button>
          )}
          {mine && (
            <button
              title="编辑"
              onClick={() => {
                const body = prompt('编辑评论：', c.body)?.trim()
                if (body && body !== c.body) act(() => api.updateComment(c.id, { body }))
              }}
            >
              ✎
            </button>
          )}
          {(mine || level === 'full') && (
            <button title="删除" onClick={() => confirm('删除这条评论？') && act(() => api.deleteComment(c.id))}>
              🗑
            </button>
          )}
        </span>
      </div>
      <div className="comment-body">{renderMentions(c.body)}</div>
    </div>
  )
}

function renderMentions(body: string) {
  return body.split(/(@[^\s@]+)/g).map((part, i) => (part.startsWith('@') ? <span key={i} className="mention">{part}</span> : part))
}

function Composer({
  pageId, parentId, onSent, placeholder, autoFocus,
}: { pageId: string; parentId?: string; onSent: () => void; placeholder: string; autoFocus?: boolean }) {
  const { users } = usePages()
  const [text, setText] = useState('')
  const [mentions, setMentions] = useState<Map<string, string>>(new Map()) // 名称 → 用户 id
  const [query, setQuery] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const ref = useRef<HTMLTextAreaElement>(null)
  const candidates = query === null ? [] : [...users.values()].filter((u) => u.is_active && u.name.toLowerCase().includes(query.toLowerCase())).slice(0, 6)

  const onInput = (value: string) => {
    setText(value)
    const caret = ref.current?.selectionStart ?? value.length
    const m = /@([^\s@]*)$/.exec(value.slice(0, caret))
    setQuery(m ? m[1] : null)
  }
  const choose = (id: string, name: string) => {
    const caret = ref.current?.selectionStart ?? text.length
    const before = text.slice(0, caret).replace(/@([^\s@]*)$/, `@${name} `)
    setText(before + text.slice(caret))
    setMentions(new Map(mentions).set(name, id))
    setQuery(null)
    ref.current?.focus()
  }
  const send = async () => {
    const body = text.trim()
    if (!body || busy) return
    setBusy(true)
    try {
      const ids = [...mentions.entries()].filter(([name]) => body.includes(`@${name}`)).map(([, id]) => id)
      await api.addComment(pageId, { body, parent_id: parentId ?? null, mentions: ids })
      setText('')
      setMentions(new Map())
      onSent()
    } catch (err) {
      alert(err instanceof Error ? err.message : '发送失败')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="composer">
      <textarea
        ref={ref}
        rows={2}
        autoFocus={autoFocus}
        placeholder={placeholder}
        value={text}
        onChange={(e) => onInput(e.target.value)}
        onKeyDown={(e) => {
          if (candidates.length && (e.key === 'Enter' || e.key === 'Tab')) {
            e.preventDefault()
            choose(candidates[0].id, candidates[0].name)
          } else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
            e.preventDefault()
            send()
          }
        }}
      />
      {candidates.length > 0 && (
        <div className="mention-list">
          {candidates.map((u) => (
            <button key={u.id} onMouseDown={(e) => { e.preventDefault(); choose(u.id, u.name) }}>
              <span className="avatar mini" style={{ background: colorFor(u.id) }}>{initials(u.name)}</span>
              {u.name}
              <span className="muted small">{u.email}</span>
            </button>
          ))}
        </div>
      )}
      <div className="composer-actions">
        <span className="muted small">Ctrl + Enter 发送</span>
        <button className="btn primary small" disabled={!text.trim() || busy} onClick={send}>
          发送
        </button>
      </div>
    </div>
  )
}
