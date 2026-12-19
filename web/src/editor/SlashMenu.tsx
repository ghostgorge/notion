import { useEffect, useRef, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { slashStore } from './slash'

export default function SlashMenu() {
  const s = useSyncExternalStore(slashStore.subscribe, slashStore.get)
  const listRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    listRef.current?.querySelector('.active')?.scrollIntoView({ block: 'nearest' })
  }, [s.index])

  if (!s.open || !s.rect) return null
  const below = s.rect.bottom + 320 < window.innerHeight
  const style = below ? { left: s.rect.left, top: s.rect.bottom + 6 } : { left: s.rect.left, bottom: window.innerHeight - s.rect.top + 6 }

  return createPortal(
    <div className="slash-menu popover" style={style} ref={listRef} onMouseDown={(e) => e.preventDefault()}>
      <div className="slash-title muted small">插入块</div>
      {s.items.map((item, i) => (
        <button key={item.title} className={i === s.index ? 'active' : ''} onClick={() => s.select(item)}>
          <span className="slash-icon">{item.icon}</span>
          <span>
            <div>{item.title}</div>
            <div className="muted small">{item.hint}</div>
          </span>
        </button>
      ))}
    </div>,
    document.body,
  )
}
