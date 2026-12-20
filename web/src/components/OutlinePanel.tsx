import { useEffect, useState } from 'react'
import type { Editor } from '@tiptap/react'

interface Heading {
  level: number
  text: string
  pos: number
}

function collect(editor: Editor): Heading[] {
  const out: Heading[] = []
  editor.state.doc.descendants((node, pos) => {
    if (node.type.name === 'heading') {
      out.push({ level: node.attrs.level, text: node.textContent, pos })
      return false
    }
    return node.type.name !== 'table' && !node.isTextblock
  })
  return out
}

/** 大纲：按标题层级列出本页结构，点击跳转；滚动时高亮当前所在章节 */
export default function OutlinePanel({ editor, onClose }: { editor: Editor | null; onClose: () => void }) {
  const [headings, setHeadings] = useState<Heading[]>([])
  const [active, setActive] = useState(-1)

  useEffect(() => {
    if (!editor) return
    let timer: number | undefined
    const update = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => setHeadings(collect(editor)), 150)
    }
    setHeadings(collect(editor))
    editor.on('update', update)
    return () => {
      window.clearTimeout(timer)
      editor.off('update', update)
    }
  }, [editor])

  useEffect(() => {
    if (!editor || !headings.length) return
    const scroller = editor.view.dom.closest('.main')
    if (!scroller) return
    const onScroll = () => {
      const top = scroller.getBoundingClientRect().top + 80
      let idx = -1
      headings.forEach((h, i) => {
        const el = editor.view.nodeDOM(h.pos) as HTMLElement | null
        if (el && el.getBoundingClientRect().top <= top) idx = i
      })
      setActive(idx)
    }
    onScroll()
    scroller.addEventListener('scroll', onScroll, { passive: true })
    return () => scroller.removeEventListener('scroll', onScroll)
  }, [editor, headings])

  const min = Math.min(...headings.map((h) => h.level), 3)
  return (
    <aside className="outline-panel">
      <div className="outline-head">
        <span>大纲</span>
        <button className="icon-btn tiny" title="关闭大纲" onClick={onClose}>
          ✕
        </button>
      </div>
      {headings.length === 0 && <div className="muted small">正文中的标题会显示在这里</div>}
      {headings.map((h, i) => (
        <button
          key={`${h.pos}-${i}`}
          className={`outline-item ${i === active ? 'active' : ''}`}
          style={{ paddingLeft: 8 + (h.level - min) * 14 }}
          onClick={() => {
            if (!editor) return
            const el = editor.view.nodeDOM(h.pos) as HTMLElement | null
            el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
            editor.chain().setTextSelection(h.pos + 1).run()
          }}
        >
          {h.text || <span className="muted">（空标题）</span>}
        </button>
      ))}
    </aside>
  )
}
