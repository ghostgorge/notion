import { useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { createStore, useStore } from '../lib/store'

export interface PickerItem {
  key: string
  icon: string
  title: string
  hint: string
  data: unknown
}

interface PickerState {
  open: boolean
  title: string
  items: PickerItem[]
  index: number
  rect: DOMRect | null
  select: (item: PickerItem) => void
}

export const pickerStore = createStore<PickerState>({ open: false, title: '', items: [], index: 0, rect: null, select: () => {} })

/** 「[[」页面链接与「#」标签的候选列表 */
export default function PickerMenu() {
  const s = useStore(pickerStore)
  const listRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    listRef.current?.querySelector('.active')?.scrollIntoView({ block: 'nearest' })
  }, [s.index])

  if (!s.open || !s.rect || !s.items.length) return null
  const below = s.rect.bottom + 300 < window.innerHeight
  const style = below ? { left: s.rect.left, top: s.rect.bottom + 6 } : { left: s.rect.left, bottom: window.innerHeight - s.rect.top + 6 }
  return createPortal(
    <div className="slash-menu picker-menu popover" style={style} ref={listRef} onMouseDown={(e) => e.preventDefault()}>
      <div className="slash-title muted small">{s.title}</div>
      {s.items.map((item, i) => (
        <button key={item.key} className={i === s.index ? 'active' : ''} onMouseEnter={() => pickerStore.set({ index: i })} onClick={() => s.select(item)}>
          <span className="picker-icon">{item.icon}</span>
          <span className="picker-title">{item.title}</span>
          {item.hint && <span className="muted small">{item.hint}</span>}
        </button>
      ))}
    </div>,
    document.body,
  )
}
