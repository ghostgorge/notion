// 编辑器中的写作助手：选中文字后润色 / 纠错 / 缩写 / 扩写 / 翻译 / 摘要，或在光标处续写、生成大纲。
import { copyText } from '../lib/util'
import type { Editor } from '@tiptap/react'
import { useEffect, useRef, useState } from 'react'
import { renderMarkdown } from '../lib/markdown'
import { streamSSE } from '../lib/stream'

export interface AIRequest {
  mode: 'selection' | 'cursor'
  from: number
  to: number
  text: string
}

type Listener = (r: AIRequest | null) => void
let current: AIRequest | null = null
const listeners = new Set<Listener>()
export const aiStore = {
  open(editor: Editor, mode?: 'selection' | 'cursor') {
    const { from, to, empty } = editor.state.selection
    const useSelection = mode ? mode === 'selection' : !empty
    const text = useSelection
      ? editor.state.doc.textBetween(from, to, '\n')
      : editor.state.doc.textBetween(Math.max(0, from - 3000), from, '\n')
    current = { mode: useSelection ? 'selection' : 'cursor', from, to, text }
    listeners.forEach((l) => l(current))
  },
  close() {
    current = null
    listeners.forEach((l) => l(null))
  },
  subscribe(l: Listener) {
    listeners.add(l)
    return () => {
      listeners.delete(l)
    }
  },
}

type AIAction = { action: string; label: string; language?: string }
const SELECTION_ACTIONS: AIAction[] = [
  { action: 'polish', label: '润色' },
  { action: 'fix', label: '纠正错别字' },
  { action: 'shorten', label: '缩写' },
  { action: 'expand', label: '扩写' },
  { action: 'summarize', label: '总结' },
  { action: 'translate', label: '翻译成英文', language: '英文' },
  { action: 'translate', label: '翻译成中文', language: '中文' },
]
const CURSOR_ACTIONS: AIAction[] = [
  { action: 'continue', label: '续写' },
  { action: 'outline', label: '生成大纲' },
  { action: 'summarize', label: '总结上文' },
]

export default function AIWriter({ editor, pageTitle }: { editor: Editor; pageTitle: string }) {
  const [req, setReq] = useState<AIRequest | null>(null)
  const [instruction, setInstruction] = useState('')
  const [result, setResult] = useState('')
  const [state, setState] = useState<'idle' | 'running' | 'done' | 'error'>('idle')
  const [last, setLast] = useState<{ action: string; language?: string } | null>(null)
  const abort = useRef<AbortController | null>(null)
  const input = useRef<HTMLInputElement>(null)

  useEffect(
    () =>
      aiStore.subscribe((r) => {
        abort.current?.abort()
        setReq(r)
        setResult('')
        setState('idle')
        setInstruction('')
        setTimeout(() => input.current?.focus(), 30)
      }),
    [],
  )
  useEffect(() => () => abort.current?.abort(), [])

  if (!req) return null

  const run = async (action: string, language?: string) => {
    if (action === 'custom' && !instruction.trim()) return
    abort.current?.abort()
    abort.current = new AbortController()
    setLast({ action, language })
    setResult('')
    setState('running')
    let text = ''
    let failed = false
    const context = `文档标题：${pageTitle || '无标题'}\n${editor.state.doc.textBetween(0, Math.min(editor.state.doc.content.size, 4000), '\n')}`
    const source = req.text.trim() || pageTitle || '（空白文档）'
    try {
      await streamSSE(
        '/api/ai/write',
        { action, text: source, context: req.mode === 'selection' ? context : '', instruction, language: language ?? '英文' },
        (d) => {
          if (typeof d.content === 'string') {
            text += d.content
            setResult(text)
          }
          if (typeof d.error === 'string') {
            failed = true
            setResult(d.error)
          }
        },
        abort.current.signal,
      )
      setState(failed ? 'error' : 'done')
    } catch (err) {
      if ((err as Error).name === 'AbortError') return
      setResult(err instanceof Error ? err.message : '生成失败')
      setState('error')
    }
  }

  const html = () => renderMarkdown(result)
  const replace = () => {
    editor.chain().focus().insertContentAt({ from: req.from, to: req.to }, html()).run()
    aiStore.close()
  }
  const insertBelow = () => {
    const pos = req.mode === 'selection' ? req.to : req.from
    const $pos = editor.state.doc.resolve(pos)
    // 插到当前块之后，避免把一段话从中间断开
    const after = $pos.depth > 0 ? $pos.after(1) : pos
    editor.chain().focus().insertContentAt(after, html()).run()
    aiStore.close()
  }

  const actions = req.mode === 'selection' ? SELECTION_ACTIONS : CURSOR_ACTIONS
  return (
    <div className="ai-panel" onMouseDown={(e) => e.stopPropagation()}>
      <div className="ai-panel-head">
        <span>✨ AI 写作</span>
        <span className="muted small">{req.mode === 'selection' ? `已选中 ${req.text.length} 字` : '在光标处生成'}</span>
        <button className="icon-btn tiny" onClick={() => aiStore.close()} aria-label="关闭">
          ✕
        </button>
      </div>
      {state === 'idle' && (
        <div className="ai-actions">
          {actions.map((a) => (
            <button key={a.label} className="btn small" onClick={() => run(a.action, a.language)}>
              {a.label}
            </button>
          ))}
        </div>
      )}
      <form
        className="ai-custom"
        onSubmit={(e) => {
          e.preventDefault()
          run('custom')
        }}
      >
        <input
          ref={input}
          value={instruction}
          placeholder={req.mode === 'selection' ? '或输入要求，例如：改成正式的通知语气' : '或输入要求，例如：写一份项目启动会的议程'}
          onChange={(e) => setInstruction(e.target.value)}
          onKeyDown={(e) => e.key === 'Escape' && aiStore.close()}
        />
        <button className="btn small primary" disabled={!instruction.trim() || state === 'running'}>
          生成
        </button>
      </form>
      {state !== 'idle' && (
        <>
          <div className={`ai-result md ${state === 'error' ? 'error' : ''}`} dangerouslySetInnerHTML={{ __html: result ? html() : '<p class="muted">正在生成…</p>' }} />
          <div className="ai-result-actions">
            {state === 'running' ? (
              <button className="btn small" onClick={() => { abort.current?.abort(); setState('done') }}>
                停止
              </button>
            ) : (
              <>
                {state === 'done' && req.mode === 'selection' && (
                  <button className="btn small primary" onClick={replace}>
                    替换选中内容
                  </button>
                )}
                {state === 'done' && (
                  <button className={`btn small ${req.mode === 'cursor' ? 'primary' : ''}`} onClick={insertBelow}>
                    插入到下方
                  </button>
                )}
                {last && (
                  <button className="btn small" onClick={() => run(last.action, last.language)}>
                    重新生成
                  </button>
                )}
                <button className="btn small ghost" onClick={() => copyText(result)}>
                  复制
                </button>
                <button className="btn small ghost" onClick={() => aiStore.close()}>
                  放弃
                </button>
              </>
            )}
          </div>
        </>
      )}
    </div>
  )
}
