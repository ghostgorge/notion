import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, LEVEL_NAMES, type Level, type Notification } from '../lib/api'
import { usePages } from '../lib/pages'
import { colorFor, initials, pageTitle, relativeTime } from '../lib/util'
import Modal from './Modal'

const VERB: Record<string, string> = { mention: '在评论中提到了你', reply: '回复了讨论', share: '与你共享了页面', automation: '自动化通知' }

export default function NotificationsDialog({ onClose }: { onClose: () => void }) {
  const [items, setItems] = useState<Notification[] | null>(null)
  const { users } = usePages()
  const navigate = useNavigate()

  useEffect(() => {
    api.notifications().then(setItems)
  }, [])

  const openItem = async (n: Notification) => {
    if (!n.read_at) await api.markRead([n.id])
    onClose()
    if (n.page_id) navigate(`/p/${n.page_id}${n.type === 'share' ? '' : '?comments=1'}`)
  }

  const readAll = async () => {
    await api.markRead()
    setItems((list) => list?.map((n) => ({ ...n, read_at: n.read_at ?? new Date().toISOString() })) ?? null)
  }

  return (
    <Modal title="通知" onClose={onClose}>
      <div className="members-toolbar">
        <span className="muted small">最近 50 条</span>
        <button className="btn small" onClick={readAll}>
          全部标为已读
        </button>
      </div>
      <div className="list">
        {items === null && <div className="muted empty">加载中…</div>}
        {items?.length === 0 && <div className="muted empty">暂无通知</div>}
        {items?.map((n) => {
          const actor = n.actor_id ? users.get(n.actor_id) : undefined
          return (
            <button key={n.id} className={`list-row notification ${n.read_at ? '' : 'unread'}`} onClick={() => openItem(n)}>
              <span className="avatar" style={{ background: colorFor(n.actor_id ?? 'x') }}>
                {initials(actor?.name ?? '系')}
              </span>
              <span className="grow">
                <div>
                  <b>{actor?.name ?? '系统'}</b> {VERB[n.type] ?? n.type} <b>{pageTitle(n.page_title)}</b>
                  {n.type === 'share' && LEVEL_NAMES[n.body as Level] && <span className="tag">{LEVEL_NAMES[n.body as Level]}</span>}
                </div>
                {n.type !== 'share' && n.body && <div className="muted small clamp">{n.body}</div>}
              </span>
              <span className="muted small">{relativeTime(n.created_at)}</span>
            </button>
          )
        })}
      </div>
    </Modal>
  )
}
