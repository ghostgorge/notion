import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import Modal from './Modal'

/** 源码模式：以 Markdown 查看和编辑整页内容，保存后替换页面正文（协作者会实时看到结果） */
export default function SourceDialog({ pageId, canEdit, onClose }: { pageId: string; canEdit: boolean; onClose: () => void }) {
  const [source, setSource] = useState<string | null>(null)
  const [original, setOriginal] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const area = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    api
      .pageContent(pageId, 'markdown')
      .then((r) => {
        setSource(r.content)
        setOriginal(r.content)
        requestAnimationFrame(() => area.current?.focus())
      })
      .catch((err) => setError(err instanceof Error ? err.message : '加载失败'))
  }, [pageId])

  const save = async () => {
    if (source === null) return
    setBusy(true)
    setError('')
    try {
      await api.replaceContent(pageId, source)
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
      setBusy(false)
    }
  }
  const dirty = source !== null && source !== original
  const close = () => {
    if (dirty && !confirm('源码有未保存的修改，确定放弃？')) return
    onClose()
  }

  return (
    <Modal title="源码模式（Markdown）" onClose={close} width={900} className="source-modal">
      {source === null && !error && <div className="muted">加载中…</div>}
      {source !== null && (
        <textarea
          ref={area}
          className="source-editor"
          value={source}
          readOnly={!canEdit}
          spellCheck={false}
          onChange={(e) => setSource(e.target.value)}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === 's') {
              e.preventDefault()
              if (canEdit && dirty) save()
            } else if (e.key === 'Tab') {
              e.preventDefault()
              const el = e.currentTarget
              const { selectionStart: a, selectionEnd: b } = el
              const next = `${source.slice(0, a)}  ${source.slice(b)}`
              setSource(next)
              requestAnimationFrame(() => el.setSelectionRange(a + 2, a + 2))
            }
          }}
        />
      )}
      {error && <div className="form-error">{error}</div>}
      <div className="modal-actions">
        <span className="muted small grow">支持 [[页面链接]]、#标签、$公式$、```mermaid 图表。{canEdit && '保存将替换整页正文，Ctrl + S 保存。'}</span>
        <button className="btn" onClick={close}>
          {canEdit ? '取消' : '关闭'}
        </button>
        {canEdit && (
          <button className="btn primary" disabled={!dirty || busy} onClick={save}>
            {busy ? '保存中…' : '保存'}
          </button>
        )}
      </div>
    </Modal>
  )
}
