import { useRef, useState, type DragEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import { usePages } from '../lib/pages'
import Modal from './Modal'
import type { NewTarget } from './Layout'

const ACCEPT = '.md,.markdown,.html,.htm,.docx,.txt,.csv,.xlsx,.zip'

export default function ImportDialog({ target, onClose }: { target: NewTarget; onClose: () => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [over, setOver] = useState(false)
  const { refresh } = usePages()
  const navigate = useNavigate()

  const run = async (files: File[]) => {
    if (!files.length) return
    setBusy(true)
    setError('')
    let last = ''
    for (const f of files) {
      try {
        const isZip = /\.zip$/i.test(f.name)
        const p = isZip ? await api.importVault(f, target.parentId, target.private) : await api.importFile(f, target.parentId, target.private)
        last = p.id
      } catch (err) {
        setError(`「${f.name}」导入失败：${err instanceof Error ? err.message : ''}`)
      }
    }
    await refresh()
    setBusy(false)
    if (last) {
      onClose()
      navigate(`/p/${last}`)
    }
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    run(Array.from(e.dataTransfer.files))
  }

  return (
    <Modal title="导入" onClose={onClose}>
      <div
        className={`dropzone ${over ? 'over' : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        onClick={() => input.current?.click()}
      >
        {busy ? '正在导入…' : '点击选择文件，或把文件拖到这里'}
        <div className="muted small">
          文档：Markdown（.md）、Word（.docx）、网页（.html）、纯文本（.txt）
          <br />
          表格：CSV、Excel（.xlsx）将导入为数据库，自动识别数字、日期、选项等字段类型
          <br />
          Markdown 库：整个笔记文件夹打包成 .zip（兼容 Obsidian 等工具），保留目录层级、[[双向链接]]、#标签与图片附件
        </div>
      </div>
      {error && <div className="form-error">{error}</div>}
      <input
        ref={input}
        type="file"
        hidden
        multiple
        accept={ACCEPT}
        onChange={(e) => {
          const files = Array.from(e.target.files ?? [])
          e.target.value = ''
          run(files)
        }}
      />
    </Modal>
  )
}
