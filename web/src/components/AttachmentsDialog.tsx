import { useEffect, useState } from 'react'
import { api, type UploadedFile } from '../lib/api'
import { relativeTime } from '../lib/util'
import Modal from './Modal'

const STATUS: Record<UploadedFile['status'], string> = {
  pending: '排队中',
  processing: '解析中',
  done: '已解析',
  failed: '解析失败',
  skipped: '无需解析',
}

const SOURCE: Record<string, string> = {
  text: '文本',
  pdf: 'PDF 文字层',
  office: 'Office 文档',
  ocr: '图片文字识别',
  asr: '语音转文字',
}

function size(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

function kindIcon(f: UploadedFile): string {
  const k = f.meta.kind
  if (k === 'image') return '🖼'
  if (k === 'pdf') return '📕'
  if (k === 'audio') return '🎧'
  if (k === 'video') return '🎬'
  if (k === 'docx') return '📘'
  if (k === 'xlsx') return '📗'
  if (k === 'pptx') return '📙'
  return '📎'
}

function describe(f: UploadedFile): string {
  const parts = [size(f.size)]
  if (f.meta.pages) parts.push(`${f.meta.pages} 页`)
  if (f.meta.slides) parts.push(`${f.meta.slides} 张幻灯片`)
  if (f.meta.width && f.meta.height) parts.push(`${f.meta.width}×${f.meta.height}`)
  if (f.meta.duration) {
    const d = Math.round(f.meta.duration)
    parts.push(`${Math.floor(d / 60)}:${String(d % 60).padStart(2, '0')}`)
  }
  if (f.text_length) parts.push(`${f.text_length.toLocaleString()} 字`)
  return parts.join(' · ')
}

export default function AttachmentsDialog({ pageId, canEdit, onClose }: { pageId: string; canEdit: boolean; onClose: () => void }) {
  const [files, setFiles] = useState<UploadedFile[] | null>(null)
  const [viewing, setViewing] = useState<{ file: UploadedFile; text: string } | null>(null)
  const [msg, setMsg] = useState('')

  const load = () => api.pageFiles(pageId).then(setFiles).catch(() => setFiles([]))
  useEffect(() => {
    load()
  }, [pageId])

  // 有文件在解析中时自动刷新
  const busy = files?.some((f) => f.status === 'pending' || f.status === 'processing')
  useEffect(() => {
    if (!busy) return
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [busy])

  const view = async (f: UploadedFile) => {
    const res = await api.fileText(f.id)
    setViewing({ file: f, text: res.text })
  }

  const insert = async (f: UploadedFile, text?: string) => {
    const body = text ?? (await api.fileText(f.id)).text
    if (!body.trim()) return
    await api.appendContent(pageId, `附件「${f.name}」中的文字（${SOURCE[f.text_source ?? ''] ?? '提取'}）：\n\n${body}`, 'text')
    setMsg(`已把「${f.name}」的文字插入到页面末尾`)
    setViewing(null)
  }

  const reprocess = async (f: UploadedFile) => {
    await api.reprocessFile(f.id)
    load()
  }

  if (viewing) {
    return (
      <Modal title={`「${viewing.file.name}」中的文字`} onClose={() => setViewing(null)} width={760}>
        <div className="muted small" style={{ marginBottom: 8 }}>
          来源：{SOURCE[viewing.file.text_source ?? ''] ?? '—'} · {viewing.text.length.toLocaleString()} 字
        </div>
        <pre className="extracted-text">{viewing.text || '（没有识别出文字）'}</pre>
        <div className="form-actions">
          <button className="btn" onClick={() => navigator.clipboard?.writeText(viewing.text)}>
            复制
          </button>
          {canEdit && viewing.text && (
            <button className="btn primary" onClick={() => insert(viewing.file, viewing.text)}>
              插入到页面
            </button>
          )}
        </div>
      </Modal>
    )
  }

  return (
    <Modal title="附件与识别结果" onClose={onClose} width={760}>
      <p className="muted small">
        上传到页面中的 PDF、Word、Excel、PPT、图片和音视频会在后台自动提取文字（扫描件与图片使用 OCR，音视频使用语音转写），可以被全文搜索。
      </p>
      {msg && <div className="notice">{msg}</div>}
      {files === null ? (
        <div className="muted">加载中…</div>
      ) : files.length === 0 ? (
        <div className="empty muted">这个页面还没有附件。在正文中输入 / 选择「图片」或「文件」，或者直接把文件拖进来。</div>
      ) : (
        <div className="attachments">
          {files.map((f) => (
            <div key={f.id} className="attachment">
              <a className="attachment-thumb" href={f.url} target="_blank" rel="noreferrer">
                {f.thumbnail_url ? <img src={f.thumbnail_url} alt="" loading="lazy" /> : <span>{kindIcon(f)}</span>}
              </a>
              <div className="attachment-body">
                <a className="attachment-name" href={f.url} target="_blank" rel="noreferrer">
                  {f.name}
                </a>
                <div className="muted small">
                  {describe(f)} · {relativeTime(f.created_at)}
                </div>
                <div className="attachment-status">
                  <span className={`tag status-${f.status}`}>{STATUS[f.status]}</span>
                  {f.text_source && f.status === 'done' && <span className="muted small">{SOURCE[f.text_source]}</span>}
                  {f.error && f.status !== 'done' && <span className="muted small" title={f.error}>{f.error.slice(0, 60)}</span>}
                </div>
              </div>
              <div className="attachment-actions">
                {f.text_length > 0 && (
                  <button className="btn small" onClick={() => view(f)}>
                    查看文字
                  </button>
                )}
                {canEdit && f.text_length > 0 && (
                  <button className="btn small" onClick={() => insert(f)}>
                    插入页面
                  </button>
                )}
                {canEdit && (f.status === 'failed' || f.status === 'done' || f.status === 'skipped') && (
                  <button className="btn small ghost" title="重新解析" onClick={() => reprocess(f)}>
                    ↻
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </Modal>
  )
}
