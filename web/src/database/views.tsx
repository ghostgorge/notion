import { useMemo, useRef, useState, type DragEvent } from 'react'
import type { DbView, Property, Row, ViewConfig } from '../lib/api'
import Cell, { CellDisplay, Tag } from './Cell'
import { useDb } from './context'
import PropertyEditor from './PropertyEditor'
import { GROUPABLE, TYPE_ICONS, displayText, groupRows, rawValue, type Ctx, type Group } from './values'

export interface ViewProps {
  view: DbView
  rows: Row[]
  props: Property[] // 可见字段（标题在第一位）
  sorted: boolean // 视图有排序时禁止手动拖动排序
  updateConfig: (patch: Partial<ViewConfig>) => void
  createRow: (properties?: Record<string, unknown>, title?: string) => void
  saveProp: (p: Property) => void
  deleteProp: (id: string) => void
  addProp: () => void
  rowMenu: (row: Row, anchor: HTMLElement) => void
  moveRow: (rowId: string, beforeId: string | null) => void
}

// ------------------------------------------------------------------ 表格

export function TableView(p: ViewProps) {
  const { canEdit, openRow } = useDb()
  const [editing, setEditing] = useState<{ prop: Property; anchor: HTMLElement } | null>(null)
  const [dragRow, setDragRow] = useState<string | null>(null)
  const [dropBefore, setDropBefore] = useState<string | null>(null)
  const widths = p.view.config.widths ?? {}
  const resizing = useRef<{ id: string; x: number; w: number } | null>(null)
  const [liveWidths, setLiveWidths] = useState<Record<string, number>>({})
  const width = (prop: Property) => liveWidths[prop.id] ?? widths[prop.id] ?? (prop.type === 'title' ? 260 : 180)

  const startResize = (e: React.MouseEvent, prop: Property) => {
    e.preventDefault()
    e.stopPropagation()
    resizing.current = { id: prop.id, x: e.clientX, w: width(prop) }
    const move = (ev: MouseEvent) => {
      const r = resizing.current
      if (!r) return
      setLiveWidths((w) => ({ ...w, [r.id]: Math.max(80, r.w + ev.clientX - r.x) }))
    }
    const up = (ev: MouseEvent) => {
      const r = resizing.current
      resizing.current = null
      window.removeEventListener('mousemove', move)
      window.removeEventListener('mouseup', up)
      if (r) p.updateConfig({ widths: { ...widths, [r.id]: Math.max(80, r.w + ev.clientX - r.x) } })
    }
    window.addEventListener('mousemove', move)
    window.addEventListener('mouseup', up)
  }

  const onDrop = (e: DragEvent, beforeId: string | null) => {
    e.preventDefault()
    if (dragRow && dragRow !== beforeId) p.moveRow(dragRow, beforeId)
    setDragRow(null)
    setDropBefore(null)
  }

  return (
    <div className="db-table-wrap">
      <table className="db-table">
        <colgroup>
          <col style={{ width: 28 }} />
          {p.props.map((prop) => (
            <col key={prop.id} style={{ width: width(prop) }} />
          ))}
          <col style={{ width: 44 }} />
        </colgroup>
        <thead>
          <tr>
            <th className="row-handle-col" />
            {p.props.map((prop) => (
              <th key={prop.id} onClick={(e) => setEditing({ prop, anchor: e.currentTarget })}>
                <span className="th-icon">{TYPE_ICONS[prop.type]}</span>
                {prop.name}
                <span className="col-resize" onMouseDown={(e) => startResize(e, prop)} onClick={(e) => e.stopPropagation()} />
              </th>
            ))}
            <th className="add-col">
              {canEdit && (
                <button className="icon-btn tiny" title="添加字段" onClick={p.addProp}>
                  ＋
                </button>
              )}
            </th>
          </tr>
        </thead>
        <tbody>
          {p.rows.map((row) => (
            <tr
              key={row.id}
              className={`${dropBefore === row.id ? 'drop-before' : ''} ${dragRow === row.id ? 'dragging' : ''}`}
              onDragOver={(e) => {
                if (!dragRow) return
                e.preventDefault()
                setDropBefore(row.id)
              }}
              onDrop={(e) => onDrop(e, row.id)}
            >
              <td className="row-handle-col">
                {canEdit && (
                  <span
                    className="row-handle"
                    draggable={!p.sorted}
                    title={p.sorted ? '视图已设置排序，不能手动拖动' : '拖动排序；点击打开菜单'}
                    onDragStart={(e) => {
                      e.dataTransfer.effectAllowed = 'move'
                      setDragRow(row.id)
                    }}
                    onDragEnd={() => {
                      setDragRow(null)
                      setDropBefore(null)
                    }}
                    onClick={(e) => p.rowMenu(row, e.currentTarget)}
                  >
                    ⋮⋮
                  </span>
                )}
              </td>
              {p.props.map((prop) => (
                <td key={prop.id} className={prop.type === 'title' ? 'title-cell' : ''}>
                  <Cell prop={prop} row={row} />
                  {prop.type === 'title' && (
                    <button className="open-row" onClick={() => openRow(row.id)}>
                      打开
                    </button>
                  )}
                </td>
              ))}
              <td />
            </tr>
          ))}
          {dragRow && (
            <tr className={`drop-end ${dropBefore === '__end' ? 'drop-before' : ''}`} onDragOver={(e) => { e.preventDefault(); setDropBefore('__end') }} onDrop={(e) => onDrop(e, null)}>
              <td colSpan={p.props.length + 2} />
            </tr>
          )}
        </tbody>
      </table>
      {canEdit && (
        <button className="db-add-row" onClick={() => p.createRow()}>
          ＋ 新建
        </button>
      )}
      <div className="db-count muted small">共 {p.rows.length} 条</div>
      {editing && (
        <PropertyEditor
          prop={editing.prop}
          anchor={editing.anchor}
          onClose={() => setEditing(null)}
          onSave={p.saveProp}
          onDelete={() => p.deleteProp(editing.prop.id)}
          onSort={(direction) => p.updateConfig({ sorts: [{ property: editing.prop.id, direction }] })}
          onHide={() => p.updateConfig({ hidden: [...(p.view.config.hidden ?? []), editing.prop.id] })}
        />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ 卡片（看板、画廊共用）

// 卡片上不显示空值
function hasValue(ctx: Ctx, row: Row, prop: Property): boolean {
  if (prop.type === 'checkbox') return true
  const raw = rawValue(row, prop)
  if (prop.type === 'formula' || prop.type === 'rollup') return displayText(ctx, row, prop) !== ''
  return !(raw === null || raw === undefined || raw === '' || (Array.isArray(raw) && raw.length === 0))
}

function Card({ row, props, onDragStart }: { row: Row; props: Property[]; onDragStart?: (e: DragEvent) => void }) {
  const { openRow, ctx } = useDb()
  const rest = props.filter((x) => x.type !== 'title')
  return (
    <div className="db-card" draggable={!!onDragStart} onDragStart={onDragStart} onClick={() => openRow(row.id)}>
      <div className="db-card-title">
        {row.icon && <span>{row.icon} </span>}
        {row.title || <span className="muted">无标题</span>}
      </div>
      {rest.filter((prop) => hasValue(ctx, row, prop)).map((prop) => (
        <div key={prop.id} className="db-card-prop">
          <CardValue prop={prop} row={row} />
        </div>
      ))}
    </div>
  )
}

function CardValue({ prop, row }: { prop: Property; row: Row }) {
  const v = prop.type === 'checkbox' ? row.properties[prop.id] : undefined
  if (prop.type === 'checkbox') return <span className="small">{v ? '☑' : '☐'} {prop.name}</span>
  return <CellDisplay prop={prop} row={row} />
}

// ------------------------------------------------------------------ 看板

export function BoardView(p: ViewProps & { allProps: Property[] }) {
  const { ctx, canEdit, updateRow } = useDb()
  const groupProp = p.allProps.find((x) => x.id === p.view.config.group_by && GROUPABLE.has(x.type))
  const candidates = p.allProps.filter((x) => GROUPABLE.has(x.type))
  const [dragId, setDragId] = useState<string | null>(null)
  const [over, setOver] = useState<string | null>(null)
  const groups = useMemo(() => (groupProp ? groupRows(ctx, groupProp, p.rows) : []), [ctx, groupProp, p.rows])

  if (!groupProp) {
    return (
      <div className="db-empty">
        <p>看板需要按一个「单选 / 多选 / 成员 / 复选框」字段分组。</p>
        {candidates.length ? (
          <select value="" onChange={(e) => p.updateConfig({ group_by: e.target.value })}>
            <option value="">选择分组字段…</option>
            {candidates.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        ) : (
          <p className="muted">请先添加一个单选字段。</p>
        )}
      </div>
    )
  }

  const valueFor = (g: Group, row?: Row): unknown => {
    if (groupProp.type === 'checkbox') return g.key === 'true'
    if (groupProp.type === 'select') return g.key
    // 多选 / 成员：替换掉原来所在的分组
    const current = ((row?.properties[groupProp.id] as string[]) ?? []).filter((k) => !groups.some((x) => x.key === k && x.key !== g.key))
    return g.key ? [...new Set([...current, g.key])] : current
  }

  const drop = (g: Group) => {
    const row = p.rows.find((r) => r.id === dragId)
    setDragId(null)
    setOver(null)
    if (!row) return
    updateRow(row, { properties: { [groupProp.id]: valueFor(g, row) } })
  }

  return (
    <div className="db-board">
      {groups.map((g) => (
        <div
          key={g.key ?? '__none'}
          className={`db-column ${over === (g.key ?? '__none') ? 'over' : ''}`}
          onDragOver={(e) => {
            if (!dragId) return
            e.preventDefault()
            setOver(g.key ?? '__none')
          }}
          onDragLeave={() => setOver(null)}
          onDrop={(e) => {
            e.preventDefault()
            drop(g)
          }}
        >
          <div className="db-column-head">
            {g.color ? <Tag option={{ id: g.key!, name: g.label, color: g.color }} /> : <span className="muted">{g.label}</span>}
            <span className="muted small">{g.rows.length}</span>
          </div>
          {g.rows.map((row) => (
            <Card
              key={row.id}
              row={row}
              props={p.props}
              onDragStart={
                canEdit
                  ? (e) => {
                      e.dataTransfer.effectAllowed = 'move'
                      setDragId(row.id)
                    }
                  : undefined
              }
            />
          ))}
          {canEdit && (
            <button className="db-add-card" onClick={() => p.createRow({ [groupProp.id]: valueFor(g) })}>
              ＋ 新建
            </button>
          )}
        </div>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ 画廊 / 列表

export function GalleryView(p: ViewProps) {
  const { canEdit } = useDb()
  return (
    <div className="db-gallery">
      {p.rows.map((row) => (
        <Card key={row.id} row={row} props={p.props} />
      ))}
      {canEdit && (
        <button className="db-card db-add-gallery" onClick={() => p.createRow()}>
          ＋ 新建
        </button>
      )}
    </div>
  )
}

export function ListView(p: ViewProps) {
  const { canEdit, openRow } = useDb()
  const rest = p.props.filter((x) => x.type !== 'title')
  return (
    <div className="db-list">
      {p.rows.map((row) => (
        <div key={row.id} className="db-list-row" onClick={() => openRow(row.id)}>
          <span className="db-list-title">
            {row.icon ?? '📄'} {row.title || <span className="muted">无标题</span>}
          </span>
          <span className="db-list-props">
            {rest.map((prop) => (
              <span key={prop.id} className="db-list-prop">
                <CardValue prop={prop} row={row} />
              </span>
            ))}
          </span>
        </div>
      ))}
      {canEdit && (
        <button className="db-add-row" onClick={() => p.createRow()}>
          ＋ 新建
        </button>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ 日历

const WEEK = ['一', '二', '三', '四', '五', '六', '日']
const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

export function CalendarView(p: ViewProps & { allProps: Property[] }) {
  const { canEdit, updateRow, openRow } = useDb()
  const dateProp = p.allProps.find((x) => x.id === p.view.config.date_property && (x.type === 'date' || x.type === 'created_time' || x.type === 'updated_time'))
  const candidates = p.allProps.filter((x) => x.type === 'date' || x.type === 'created_time' || x.type === 'updated_time')
  const [month, setMonth] = useState(() => {
    const d = new Date()
    return new Date(d.getFullYear(), d.getMonth(), 1)
  })
  const [dragId, setDragId] = useState<string | null>(null)

  const byDay = useMemo(() => {
    const map = new Map<string, Row[]>()
    if (!dateProp) return map
    for (const r of p.rows) {
      const raw = dateProp.type === 'date' ? (r.properties[dateProp.id] as string) : dateProp.type === 'created_time' ? r.created_at : r.updated_at
      if (!raw) continue
      const key = dateProp.type === 'date' ? raw.slice(0, 10) : ymd(new Date(raw))
      map.set(key, [...(map.get(key) ?? []), r])
    }
    return map
  }, [p.rows, dateProp])

  if (!dateProp) {
    return (
      <div className="db-empty">
        <p>日历需要一个日期字段。</p>
        {candidates.length ? (
          <select value="" onChange={(e) => p.updateConfig({ date_property: e.target.value })}>
            <option value="">选择日期字段…</option>
            {candidates.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        ) : (
          <p className="muted">请先添加一个日期字段。</p>
        )}
      </div>
    )
  }

  const start = new Date(month)
  start.setDate(1 - ((month.getDay() + 6) % 7)) // 从周一开始
  const days = Array.from({ length: 42 }, (_, i) => new Date(start.getFullYear(), start.getMonth(), start.getDate() + i))
  const today = ymd(new Date())
  const editableDate = canEdit && dateProp.type === 'date'
  const undated = p.rows.filter((r) => dateProp.type === 'date' && !r.properties[dateProp.id])

  return (
    <div className="db-calendar">
      <div className="cal-head">
        <strong>
          {month.getFullYear()} 年 {month.getMonth() + 1} 月
        </strong>
        <span>
          <button className="btn small" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}>‹</button>
          <button className="btn small" onClick={() => { const d = new Date(); setMonth(new Date(d.getFullYear(), d.getMonth(), 1)) }}>今天</button>
          <button className="btn small" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}>›</button>
        </span>
      </div>
      <div className="cal-grid">
        {WEEK.map((w) => (
          <div key={w} className="cal-week">
            {w}
          </div>
        ))}
        {days.map((d) => {
          const key = ymd(d)
          return (
            <div
              key={key}
              className={`cal-day ${d.getMonth() !== month.getMonth() ? 'other' : ''} ${key === today ? 'today' : ''}`}
              onDragOver={(e) => editableDate && dragId && e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                const row = p.rows.find((r) => r.id === dragId)
                setDragId(null)
                if (!row) return
                const old = (row.properties[dateProp.id] as string) ?? ''
                updateRow(row, { properties: { [dateProp.id]: old.includes('T') ? `${key}${old.slice(10)}` : key } })
              }}
            >
              <div className="cal-day-head">
                <span>{d.getDate()}</span>
                {editableDate && (
                  <button className="icon-btn tiny" title="在这天新建" onClick={() => p.createRow({ [dateProp.id]: key })}>
                    ＋
                  </button>
                )}
              </div>
              {(byDay.get(key) ?? []).map((r) => (
                <div
                  key={r.id}
                  className="cal-item"
                  draggable={editableDate}
                  onDragStart={() => setDragId(r.id)}
                  onClick={() => openRow(r.id)}
                  title={r.title}
                >
                  {r.icon ?? ''} {r.title || '无标题'}
                </div>
              ))}
            </div>
          )
        })}
      </div>
      {undated.length > 0 && (
        <div className="cal-undated muted small">
          另有 {undated.length} 条记录没有设置「{dateProp.name}」：
          {undated.slice(0, 10).map((r) => (
            <button key={r.id} className="relation-chip" onClick={() => openRow(r.id)}>
              {r.title || '无标题'}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
