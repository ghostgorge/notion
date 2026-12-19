import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type Page } from '../lib/api'
import { usePages } from '../lib/pages'
import { pageTitle, relativeTime } from '../lib/util'
import Modal from './Modal'

export default function TrashDialog({ onClose }: { onClose: () => void }) {
  const [items, setItems] = useState<Page[] | null>(null)
  const { refresh, refreshFavorites } = usePages()
  const navigate = useNavigate()

  const load = () => api.trash().then(setItems)
  useEffect(() => {
    load()
  }, [])

  const restore = async (p: Page) => {
    await api.restorePage(p.id)
    await Promise.all([load(), refresh(), refreshFavorites()])
    navigate(`/p/${p.id}`)
    onClose()
  }

  const purge = async (p: Page) => {
    if (!confirm(`彻底删除「${pageTitle(p.title)}」及其所有子页面？此操作无法撤销。`)) return
    try {
      await api.purgePage(p.id)
      await load()
    } catch (err) {
      alert(err instanceof Error ? err.message : '删除失败')
    }
  }

  return (
    <Modal title="回收站" onClose={onClose}>
      <div className="list">
        {items === null && <div className="muted empty">加载中…</div>}
        {items?.length === 0 && <div className="muted empty">回收站是空的</div>}
        {items?.map((p) => (
          <div key={p.id} className="list-row">
            <span className="tree-icon">{p.icon || '📄'}</span>
            <span className="grow">{pageTitle(p.title)}</span>
            <span className="muted small">{p.deleted_at && relativeTime(p.deleted_at)}删除</span>
            <button className="btn small" onClick={() => restore(p)}>
              恢复
            </button>
            <button className="btn small danger" onClick={() => purge(p)}>
              彻底删除
            </button>
          </div>
        ))}
      </div>
    </Modal>
  )
}
