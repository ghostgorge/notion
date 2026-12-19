import { useEffect, useMemo, useRef, useState } from 'react'
import { fuzzyScore, useCommands, type Command } from '../lib/commands'
import Modal from './Modal'

const RECENT_KEY = 'weimian.recentCommands'

/** 命令面板（Ctrl + Shift + P）：所有功能都能用键盘找到并执行 */
export default function CommandPalette({ onClose }: { onClose: () => void }) {
  const commands = useCommands()
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  const listRef = useRef<HTMLDivElement>(null)
  const recent = useMemo<string[]>(() => {
    try {
      return JSON.parse(localStorage.getItem(RECENT_KEY) ?? '[]')
    } catch {
      return []
    }
  }, [])

  const list = useMemo(() => {
    const scored = commands
      .map((c) => ({ c, s: Math.max(fuzzyScore(c.title, q), fuzzyScore(`${c.group} ${c.keywords ?? ''}`, q) * 0.6) }))
      .filter((x) => x.s > 0)
    if (!q) {
      const rank = (c: Command) => {
        const i = recent.indexOf(c.id)
        return i < 0 ? 999 : i
      }
      return scored.map((x) => x.c).sort((a, b) => rank(a) - rank(b))
    }
    return scored.sort((a, b) => b.s - a.s).map((x) => x.c)
  }, [commands, q, recent])

  useEffect(() => setActive(0), [q])
  useEffect(() => {
    listRef.current?.querySelector('.active')?.scrollIntoView({ block: 'nearest' })
  }, [active])

  const run = (c: Command) => {
    localStorage.setItem(RECENT_KEY, JSON.stringify([c.id, ...recent.filter((id) => id !== c.id)].slice(0, 8)))
    onClose()
    setTimeout(c.run, 0)
  }

  return (
    <Modal onClose={onClose} width={560} className="search-modal palette">
      <input
        className="search-input"
        placeholder="输入命令，例如：今日笔记、关系图谱、专注模式…"
        value={q}
        autoFocus
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') {
            e.preventDefault()
            setActive((a) => Math.min(a + 1, list.length - 1))
          } else if (e.key === 'ArrowUp') {
            e.preventDefault()
            setActive((a) => Math.max(a - 1, 0))
          } else if (e.key === 'Enter' && list[active]) run(list[active])
        }}
      />
      <div className="search-results" ref={listRef}>
        {list.length === 0 && <div className="muted empty">没有匹配的命令</div>}
        {list.map((c, i) => (
          <button key={c.id} className={`palette-item ${i === active ? 'active' : ''}`} onMouseEnter={() => setActive(i)} onClick={() => run(c)}>
            <span className="palette-group">{c.group}</span>
            <span className="grow">{c.title}</span>
            {c.shortcut && <kbd>{c.shortcut}</kbd>}
          </button>
        ))}
      </div>
    </Modal>
  )
}
