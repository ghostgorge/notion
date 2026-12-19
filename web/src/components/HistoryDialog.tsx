import { useEffect, useState } from 'react'
import { api, atLeast, type Level, type Version } from '../lib/api'
import { usePages } from '../lib/pages'
import Modal from './Modal'

const KIND: Record<string, string> = { auto: '自动保存', manual: '手动保存', restore: '恢复前备份' }

export default function HistoryDialog({ pageId, level, onClose }: { pageId: string; level: Level; onClose: () => void }) {
  const [items, setItems] = useState<Version[] | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [preview, setPreview] = useState<string>('')
  const [busy, setBusy] = useState(false)
  const { users } = usePages()
  const canEdit = atLeast(level, 'edit')

  const load = () =>
    api.versions(pageId).then((list) => {
      setItems(list)
      if (list.length && !selected) setSelected(list[0].id)
    })
  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageId])

  useEffect(() => {
    if (!selected) return
    setPreview('')
    api.version(selected).then((v) => setPreview(v.html || '<p class="muted">（空白）</p>'))
  }, [selected])

  const save = async () => {
    setBusy(true)
    try {
      const v = await api.saveVersion(pageId)
      await load()
      setSelected(v.id)
    } catch (err) {
      alert(err instanceof Error ? err.message : '保存失败')
    } finally {
      setBusy(false)
    }
  }

  const restore = async () => {
    if (!selected || !confirm('把页面恢复到这个版本？当前内容会先自动备份为一个版本。')) return
    setBusy(true)
    try {
      await api.restoreVersion(selected)
      onClose()
    } catch (err) {
      alert(err instanceof Error ? err.message : '恢复失败')
      setBusy(false)
    }
  }

  return (
    <Modal title="历史版本" onClose={onClose} width={960} className="history-modal">
      <div className="history">
        <div className="history-list">
          {canEdit && (
            <button className="btn small block" onClick={save} disabled={busy}>
              保存当前版本
            </button>
          )}
          {items?.length === 0 && <div className="muted small empty">还没有历史版本。编辑过程中每 10 分钟、以及所有人离开页面后会自动保存。</div>}
          {items?.map((v) => (
            <button key={v.id} className={`history-item ${selected === v.id ? 'active' : ''}`} onClick={() => setSelected(v.id)}>
              <div>{new Date(v.created_at).toLocaleString('zh-CN', { hour12: false })}</div>
              <div className="muted small">
                {KIND[v.kind] ?? v.kind}
                {v.created_by && ` · ${users.get(v.created_by)?.name ?? ''}`} · {v.size} 字
              </div>
            </button>
          ))}
        </div>
        <div className="history-preview">
          {/* 内容由服务端从文档结构生成并转义 */}
          <div className="prose" dangerouslySetInnerHTML={{ __html: preview }} />
        </div>
      </div>
      {canEdit && selected && (
        <div className="form-actions">
          <button className="btn primary" disabled={busy} onClick={restore}>
            恢复到此版本
          </button>
        </div>
      )}
    </Modal>
  )
}
