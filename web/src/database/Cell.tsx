import { useEffect, useRef, useState } from 'react'
import type { Property, Row, SelectOption } from '../lib/api'
import { colorFor, initials } from '../lib/util'
import { useDb } from './context'
import { COMPUTED, displayText, rawValue, relatedRows } from './values'
import Popover from './Popover'

export function Tag({ option, onRemove }: { option?: SelectOption; onRemove?: () => void }) {
  if (!option) return null
  return (
    <span className={`opt opt-${option.color}`}>
      {option.name || ' '}
      {onRemove && (
        <button
          className="opt-x"
          onClick={(e) => {
            e.stopPropagation()
            onRemove()
          }}
        >
          ×
        </button>
      )}
    </span>
  )
}

export function PersonChip({ id }: { id: string }) {
  const { ctx } = useDb()
  const name = ctx.users.get(id)?.name ?? '（已删除）'
  return (
    <span className="person-chip">
      <span className="avatar mini" style={{ background: colorFor(id) }}>
        {initials(name)}
      </span>
      {name}
    </span>
  )
}

/** 一个字段值：显示 + 点击编辑。 */
export default function Cell({ prop, row, wrap = false }: { prop: Property; row: Row; wrap?: boolean }) {
  const { canEdit, updateRow } = useDb()
  const ref = useRef<HTMLDivElement>(null)
  const [editing, setEditing] = useState(false)
  const editable = canEdit && !COMPUTED.has(prop.type)

  if (prop.type === 'checkbox') {
    return (
      <div className="cell cell-checkbox">
        <input
          type="checkbox"
          checked={!!row.properties[prop.id]}
          disabled={!editable}
          onChange={(e) => updateRow(row, { properties: { [prop.id]: e.target.checked } })}
        />
      </div>
    )
  }

  return (
    <div
      ref={ref}
      className={`cell cell-${prop.type} ${editable ? 'editable' : ''} ${wrap ? 'wrap' : ''}`}
      onClick={(e) => {
        if (!editable || editing) return
        e.stopPropagation()
        setEditing(true)
      }}
    >
      <CellDisplay prop={prop} row={row} />
      {editing && <CellEditor prop={prop} row={row} anchor={ref.current} onClose={() => setEditing(false)} />}
    </div>
  )
}

export function CellDisplay({ prop, row }: { prop: Property; row: Row }) {
  const { ctx } = useDb()
  const raw = rawValue(row, prop)
  switch (prop.type) {
    case 'select':
      return <Tag option={prop.options?.find((o) => o.id === raw)} />
    case 'multi_select':
      return (
        <span className="tags">
          {((raw as string[]) ?? []).map((id) => (
            <Tag key={id} option={prop.options?.find((o) => o.id === id)} />
          ))}
        </span>
      )
    case 'person':
    case 'created_by':
      return (
        <span className="tags">
          {((raw as string[]) ?? []).map((id) => (
            <PersonChip key={id} id={id} />
          ))}
        </span>
      )
    case 'url':
      if (raw && !/^(https?:|mailto:)/i.test(raw as string)) return <span>{raw as string}</span>
      return raw ? (
        <a href={raw as string} target="_blank" rel="noreferrer noopener" onClick={(e) => e.stopPropagation()}>
          {raw as string}
        </a>
      ) : null
    case 'relation':
      return (
        <span className="tags">
          {relatedRows(ctx, prop, row).map((r) => (
            <span key={r.id} className="relation-chip">
              ↗ {r.icon ? `${r.icon} ` : ''}
              {r.title || '无标题'}
            </span>
          ))}
        </span>
      )
    default: {
      const text = displayText(ctx, row, prop)
      return <span className={text.startsWith('错误：') ? 'formula-error' : ''}>{text}</span>
    }
  }
}

function CellEditor({ prop, row, anchor, onClose }: { prop: Property; row: Row; anchor: HTMLElement | null; onClose: () => void }) {
  switch (prop.type) {
    case 'select':
    case 'multi_select':
      return <SelectEditor prop={prop} row={row} anchor={anchor} onClose={onClose} />
    case 'person':
      return <PersonEditor prop={prop} row={row} anchor={anchor} onClose={onClose} />
    case 'relation':
      return <RelationEditor prop={prop} row={row} anchor={anchor} onClose={onClose} />
    case 'date':
      return <DateEditor prop={prop} row={row} anchor={anchor} onClose={onClose} />
    default:
      return <TextEditor prop={prop} row={row} anchor={anchor} onClose={onClose} />
  }
}

interface EditorProps {
  prop: Property
  row: Row
  anchor: HTMLElement | null
  onClose: () => void
}

function TextEditor({ prop, row, anchor, onClose }: EditorProps) {
  const { updateRow } = useDb()
  const initial = prop.type === 'title' ? row.title : ((row.properties[prop.id] ?? '') as string | number)
  const [value, setValue] = useState(String(initial ?? ''))
  const input = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    input.current?.focus()
    input.current?.select()
  }, [])
  const commit = () => {
    onClose()
    if (value === String(initial ?? '')) return
    if (prop.type === 'title') updateRow(row, { title: value })
    else if (prop.type === 'number') {
      const n = value.trim() === '' ? null : Number(value.replace(/,/g, ''))
      if (n !== null && isNaN(n)) return alert('请输入数字')
      updateRow(row, { properties: { [prop.id]: n } })
    } else updateRow(row, { properties: { [prop.id]: value || null } })
  }
  return (
    <Popover anchor={anchor} onClose={commit} width={Math.max(anchor?.offsetWidth ?? 240, 240)} className="text-editor">
      <textarea
        ref={input}
        value={value}
        rows={prop.type === 'text' ? 4 : 1}
        inputMode={prop.type === 'number' ? 'decimal' : undefined}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault()
            commit()
          }
        }}
      />
    </Popover>
  )
}

function DateEditor({ prop, row, anchor, onClose }: EditorProps) {
  const { updateRow } = useDb()
  const value = (row.properties[prop.id] as string) ?? ''
  const [withTime, setWithTime] = useState(value.includes('T'))
  const set = (v: string | null) => updateRow(row, { properties: { [prop.id]: v } })
  return (
    <Popover anchor={anchor} onClose={onClose} width={250} className="date-editor">
      <input
        autoFocus
        type={withTime ? 'datetime-local' : 'date'}
        value={withTime ? (value.length === 10 ? `${value}T09:00` : value) : value.slice(0, 10)}
        onChange={(e) => set(e.target.value || null)}
      />
      <label className="small">
        <input
          type="checkbox"
          checked={withTime}
          onChange={(e) => {
            setWithTime(e.target.checked)
            if (value) set(e.target.checked ? `${value.slice(0, 10)}T09:00` : value.slice(0, 10))
          }}
        />
        包含时间
      </label>
      <div className="date-quick">
        <button onClick={() => set(new Date().toISOString().slice(0, 10))}>今天</button>
        <button onClick={() => set(new Date(Date.now() + 864e5).toISOString().slice(0, 10))}>明天</button>
        <button onClick={() => { set(null); onClose() }}>清除</button>
      </div>
    </Popover>
  )
}

function SelectEditor({ prop, row, anchor, onClose }: EditorProps) {
  const { updateRow, addOption } = useDb()
  const multi = prop.type === 'multi_select'
  const raw = row.properties[prop.id]
  const selected: string[] = multi ? ((raw as string[]) ?? []) : raw ? [raw as string] : []
  const [q, setQ] = useState('')
  const options = (prop.options ?? []).filter((o) => o.name.toLowerCase().includes(q.trim().toLowerCase()))
  const exact = prop.options?.some((o) => o.name === q.trim())

  const toggle = (id: string) => {
    if (multi) {
      const next = selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]
      updateRow(row, { properties: { [prop.id]: next } })
    } else {
      updateRow(row, { properties: { [prop.id]: selected.includes(id) ? null : id } })
      onClose()
    }
  }
  const create = async () => {
    const name = q.trim()
    if (!name) return
    const id = await addOption(prop, name)
    setQ('')
    if (id) {
      if (multi) updateRow(row, { properties: { [prop.id]: [...selected, id] } })
      else {
        updateRow(row, { properties: { [prop.id]: id } })
        onClose()
      }
    }
  }

  return (
    <Popover anchor={anchor} onClose={onClose} width={260} className="select-editor">
      <div className="select-current">
        {selected.map((id) => (
          <Tag key={id} option={prop.options?.find((o) => o.id === id)} onRemove={() => toggle(id)} />
        ))}
        <input
          autoFocus
          placeholder={selected.length ? '' : '搜索或新建选项'}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              if (options.length === 1 && !exact && !q.trim()) toggle(options[0].id)
              else if (exact) toggle(prop.options!.find((o) => o.name === q.trim())!.id)
              else if (q.trim()) create()
            }
          }}
        />
      </div>
      <div className="muted small pop-hint">选择{multi ? '一个或多个' : '一个'}选项{q.trim() && !exact ? '，或按回车新建' : ''}</div>
      <div className="option-list">
        {options.map((o) => (
          <button key={o.id} className={selected.includes(o.id) ? 'chosen' : ''} onClick={() => toggle(o.id)}>
            <Tag option={o} />
            {selected.includes(o.id) && <span className="check">✓</span>}
          </button>
        ))}
        {q.trim() && !exact && (
          <button onClick={create}>
            新建 <Tag option={{ id: 'new', name: q.trim(), color: 'gray' }} />
          </button>
        )}
      </div>
    </Popover>
  )
}

function PersonEditor({ prop, row, anchor, onClose }: EditorProps) {
  const { ctx, updateRow } = useDb()
  const selected = (row.properties[prop.id] as string[]) ?? []
  const [q, setQ] = useState('')
  const users = [...ctx.users.values()].filter((u) => u.is_active && (u.name + u.email).toLowerCase().includes(q.toLowerCase()))
  const toggle = (id: string) =>
    updateRow(row, { properties: { [prop.id]: selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id] } })
  return (
    <Popover anchor={anchor} onClose={onClose} width={260}>
      <input className="pop-search" autoFocus placeholder="搜索成员" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="option-list">
        {users.map((u) => (
          <button key={u.id} className={selected.includes(u.id) ? 'chosen' : ''} onClick={() => toggle(u.id)}>
            <PersonChip id={u.id} />
            {selected.includes(u.id) && <span className="check">✓</span>}
          </button>
        ))}
      </div>
    </Popover>
  )
}

function RelationEditor({ prop, row, anchor, onClose }: EditorProps) {
  const { ctx, updateRow } = useDb()
  const info = ctx.db.related[prop.id]
  const selected = (row.properties[prop.id] as string[]) ?? []
  const [q, setQ] = useState('')
  if (!info || info.missing) {
    return (
      <Popover anchor={anchor} onClose={onClose}>
        <div className="muted small pop-hint">关联的数据库不存在或无权访问</div>
      </Popover>
    )
  }
  const rows = info.rows.filter((r) => r.id !== row.id && (r.title || '无标题').toLowerCase().includes(q.toLowerCase()))
  const toggle = (id: string) =>
    updateRow(row, { properties: { [prop.id]: selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id] } })
  return (
    <Popover anchor={anchor} onClose={onClose} width={300}>
      <input className="pop-search" autoFocus placeholder={`在「${info.title || '无标题'}」中搜索`} value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="option-list">
        {rows.slice(0, 200).map((r) => (
          <button key={r.id} className={selected.includes(r.id) ? 'chosen' : ''} onClick={() => toggle(r.id)}>
            <span>
              {r.icon ?? '📄'} {r.title || '无标题'}
            </span>
            {selected.includes(r.id) && <span className="check">✓</span>}
          </button>
        ))}
        {rows.length === 0 && <div className="muted small pop-hint">没有记录</div>}
      </div>
    </Popover>
  )
}
