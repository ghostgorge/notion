import { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import katex from 'katex'
import { createStore, useStore } from '../lib/store'

interface MathEditState {
  open: boolean
  latex: string
  display: boolean
  rect: DOMRect | null
  save: (latex: string) => void
  remove: () => void
}

const store = createStore<MathEditState>({ open: false, latex: '', display: false, rect: null, save: () => {}, remove: () => {} })

export const mathEditor = {
  open: (s: Omit<MathEditState, 'open'>) => store.set({ ...s, open: true }),
  close: () => store.set({ open: false }),
}

const SNIPPETS = [
  ['分式', '\\frac{a}{b}'],
  ['根号', '\\sqrt{x}'],
  ['求和', '\\sum_{i=1}^{n}'],
  ['积分', '\\int_{a}^{b}'],
  ['矩阵', '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}'],
  ['上下标', 'x_{i}^{2}'],
]

/** 公式编辑框：左侧 LaTeX 源码，下方实时预览（Typora 式「所见即所得 + 源码随时可见」） */
export default function MathEditor() {
  const s = useStore(store)
  const [value, setValue] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)

  useLayoutEffect(() => {
    if (s.open) setValue(s.latex)
  }, [s.open, s.latex])

  // 打开后立即聚焦输入框，避免按键落到编辑器里替换掉选中的公式节点
  useLayoutEffect(() => {
    if (s.open && input.current && document.activeElement !== input.current) {
      input.current.focus()
      input.current.select()
    }
  }, [s.open, s.rect])

  if (!s.open || !s.rect) return null
  const done = () => {
    mathEditor.close()
    s.save(value.trim())
  }
  let html = ''
  try {
    html = value.trim() ? katex.renderToString(value, { displayMode: s.display, throwOnError: false, strict: 'ignore' }) : ''
  } catch {
    html = ''
  }
  const top = Math.min(s.rect.bottom + 8, window.innerHeight - 280)
  const left = Math.max(12, Math.min(s.rect.left, window.innerWidth - 492))
  return createPortal(
    <div className="math-editor-backdrop" onMouseDown={done}>
      <div className="math-editor popover" style={{ top, left }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="math-editor-head">
          <span className="small muted">{s.display ? '公式块' : '行内公式'} · LaTeX</span>
          <span className="math-snippets">
            {SNIPPETS.map(([name, tex]) => (
              <button key={name} className="btn small" onClick={() => setValue((v) => v + tex)}>
                {name}
              </button>
            ))}
          </span>
        </div>
        <textarea
          ref={input}
          value={value}
          rows={s.display ? 4 : 2}
          spellCheck={false}
          placeholder="例如：E = mc^2"
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.preventDefault()
              mathEditor.close()
            } else if (e.key === 'Enter' && (!s.display || e.ctrlKey || e.metaKey)) {
              e.preventDefault()
              done()
            }
          }}
        />
        <div className="math-preview" dangerouslySetInnerHTML={{ __html: html || '<span class="muted small">预览</span>' }} />
        <div className="math-editor-foot">
          <span className="muted small">{s.display ? 'Ctrl + Enter 完成' : 'Enter 完成'} · Esc 取消</span>
          <span className="grow" />
          <button
            className="btn small danger"
            onClick={() => {
              mathEditor.close()
              s.remove()
            }}
          >
            删除
          </button>
          <button className="btn small primary" onClick={done}>
            完成
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
