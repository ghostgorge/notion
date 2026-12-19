import { useEffect, useState } from 'react'
import type { Editor } from '@tiptap/react'

interface Counts {
  cjk: number
  words: number
  chars: number
  paragraphs: number
}

function count(text: string): Counts {
  const cjk = (text.match(/[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]/g) ?? []).length
  const words = (text.replace(/[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]/g, ' ').match(/[A-Za-z0-9][\w'’.-]*/g) ?? []).length
  const chars = text.replace(/\s/g, '').length
  return { cjk, words, chars, paragraphs: 0 }
}

/** 底部状态栏：字数、字符数、预计阅读时间；选中文字时显示选区字数 */
export default function StatusBar({ editor }: { editor: Editor | null }) {
  const [total, setTotal] = useState<Counts | null>(null)
  const [selected, setSelected] = useState<Counts | null>(null)

  useEffect(() => {
    if (!editor) return
    let timer: number | undefined
    const update = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        const doc = editor.state.doc
        const c = count(doc.textBetween(0, doc.content.size, '\n', ' '))
        let paragraphs = 0
        doc.descendants((n) => {
          if (n.isTextblock && n.textContent.trim()) paragraphs++
        })
        setTotal({ ...c, paragraphs })
      }, 200)
    }
    const select = () => {
      const { from, to, empty } = editor.state.selection
      setSelected(empty ? null : count(editor.state.doc.textBetween(from, to, '\n', ' ')))
    }
    update()
    editor.on('update', update)
    editor.on('selectionUpdate', select)
    return () => {
      window.clearTimeout(timer)
      editor.off('update', update)
      editor.off('selectionUpdate', select)
    }
  }, [editor])

  if (!total) return null
  const words = total.cjk + total.words
  const minutes = Math.max(1, Math.round(total.cjk / 400 + total.words / 200))
  return (
    <div className="status-bar" title={`中文 ${total.cjk} 字 · 英文 ${total.words} 词 · ${total.paragraphs} 段`}>
      {selected && <span>已选 {selected.cjk + selected.words} 字</span>}
      <span>{words.toLocaleString()} 字</span>
      <span>{total.chars.toLocaleString()} 字符</span>
      <span>约 {minutes} 分钟读完</span>
    </div>
  )
}
