import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, atLeast, download, type Database, type DbView, type Property, type Row, type ViewConfig, type ViewFilter } from '../lib/api'
import { usePages } from '../lib/pages'
import { DbContext, type DbActions, type RowPatch } from './context'
import Popover from './Popover'
import AutomationsDialog from './AutomationsDialog'
import { FILTER_OPS, GROUPABLE, TYPE_ICONS, opsFor, visibleRows, type Ctx } from './values'
import { BoardView, CalendarView, GalleryView, ListView, TableView } from './views'

const VIEW_TYPES: { type: DbView['type']; name: string; icon: string }[] = [
  { type: 'table', name: '表格', icon: '▦' },
  { type: 'board', name: '看板', icon: '▥' },
  { type: 'calendar', name: '日历', icon: '📅' },
  { type: 'gallery', name: '画廊', icon: '▣' },
  { type: 'list', name: '列表', icon: '☰' },
]
const POLL_MS = 4000
const newPropId = () => `p_${Math.random().toString(16).slice(2, 10)}`

export default function DatabaseView({ databaseId }: { databaseId: string }) {
  const [db, setDb] = useState<Database | null>(null)
  const [error, setError] = useState('')
  const [viewId, setViewId] = useState<string | null>(() => localStorage.getItem(`weimian.view.${databaseId}`))
  const [search, setSearch] = useState('')
  const [pop, setPop] = useState<{ kind: 'filter' | 'sort' | 'props' | 'group' | 'addView' | 'viewMenu' | 'more'; anchor: HTMLElement } | null>(null)
  const [rowMenu, setRowMenu] = useState<{ row: Row; anchor: HTMLElement } | null>(null)
  const [autoOpen, setAutoOpen] = useState(false)
  const pending = useRef(0)
  const { users } = usePages()
  const navigate = useNavigate()

  const load = useCallback(async () => {
    try {
      setDb(await api.database(databaseId))
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载失败')
    }
  }, [databaseId])

  useEffect(() => {
    load()
  }, [load])

  // 其他人修改后自动刷新
  useEffect(() => {
    const timer = window.setInterval(async () => {
      if (document.hidden || pending.current > 0 || !db) return
      try {
        const { version } = await api.databaseVersion(databaseId)
        if (version !== db.version && pending.current === 0) load()
      } catch {
        /* 忽略 */
      }
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [databaseId, db, load])

  const canEdit = atLeast(db?.my_level, 'edit')
  const view = db?.views.find((v) => v.id === viewId) ?? db?.views[0]

  const run = useCallback(
    async <T,>(fn: () => Promise<T>): Promise<T | null> => {
      pending.current++
      try {
        return await fn()
      } catch (err) {
        alert(err instanceof Error ? err.message : '操作失败')
        load()
        return null
      } finally {
        pending.current--
      }
    },
    [load],
  )

  const patchRows = (fn: (rows: Row[]) => Row[]) => setDb((d) => (d ? { ...d, rows: fn(d.rows) } : d))

  const updateRow = useCallback(
    (row: Row, patch: RowPatch) => {
      patchRows((rows) =>
        rows.map((r) => (r.id === row.id ? { ...r, title: patch.title ?? r.title, properties: { ...r.properties, ...(patch.properties ?? {}) } } : r)),
      )
      run(async () => {
        const saved = await api.updateRow(row.id, patch)
        patchRows((rows) => rows.map((r) => (r.id === saved.id ? saved : r)))
      })
    },
    [run],
  )

  const saveSchema = useCallback(
    async (properties: Property[]) => {
      const res = await run(() => api.putSchema(databaseId, properties))
      if (res) {
        setDb((d) => (d ? { ...d, schema: res.schema } : d))
        // 关联 / 汇总字段需要服务端补充关联数据
        if (properties.some((p) => p.type === 'relation' || p.type === 'rollup')) load()
      }
      return res
    },
    [databaseId, run, load],
  )

  const addOption = useCallback(
    async (prop: Property, name: string) => {
      if (!db) return null
      const option = { id: `o_${Math.random().toString(16).slice(2, 10)}`, name, color: ['gray', 'blue', 'green', 'orange', 'purple', 'pink', 'red', 'yellow', 'brown'][(prop.options?.length ?? 0) % 9] }
      const properties = db.schema.properties.map((p) => (p.id === prop.id ? { ...p, options: [...(p.options ?? []), option] } : p))
      const res = await saveSchema(properties)
      return res ? option.id : null
    },
    [db, saveSchema],
  )

  const ctx: Ctx | null = useMemo(() => (db ? { db, users } : null), [db, users])
  const actions: DbActions | null = useMemo(
    () => (ctx ? { ctx, canEdit, updateRow, addOption, openRow: (id: string) => navigate(`/p/${id}`) } : null),
    [ctx, canEdit, updateRow, addOption, navigate],
  )

  if (error) return <div className="db-empty form-error">{error}</div>
  if (!db || !view || !ctx || !actions) return <div className="muted db-empty">加载中…</div>

  const config = view.config
  const updateConfig = (patch: Partial<ViewConfig>) => {
    const next = { ...view.config, ...patch }
    setDb((d) => (d ? { ...d, views: d.views.map((v) => (v.id === view.id ? { ...v, config: next } : v)) } : d))
    if (canEdit) run(() => api.updateView(view.id, { config: next }))
  }
  const hidden = new Set(config.hidden ?? [])
  const allProps = db.schema.properties
  const props = [allProps.find((p) => p.type === 'title')!, ...allProps.filter((p) => p.type !== 'title' && !hidden.has(p.id))]
  const rows = visibleRows(ctx, config, search)

  const createRow = async (properties: Record<string, unknown> = {}, title = '') => {
    // 按当前筛选条件预填值，新记录不会立刻「消失」
    const preset: Record<string, unknown> = {}
    for (const f of config.filters ?? []) {
      const p = allProps.find((x) => x.id === f.property)
      if (!p || f.value === undefined || f.value === '') continue
      if (f.op === 'eq' || f.op === 'contains') {
        if (p.type === 'select') preset[p.id] = f.value
        else if (p.type === 'multi_select' || p.type === 'person') preset[p.id] = [f.value]
      }
      if (f.op === 'checked') preset[p.id] = true
    }
    const row = await run(() => api.createRow(databaseId, { title, properties: { ...preset, ...properties } }))
    if (row) patchRows((list) => [...list, row])
  }

  const saveProp = (prop: Property) => saveSchema(allProps.map((p) => (p.id === prop.id ? prop : p)))
  const deleteProp = (id: string) => saveSchema(allProps.filter((p) => p.id !== id))
  const addProp = () => saveSchema([...allProps, { id: newPropId(), name: `字段 ${allProps.length}`, type: 'text' }])
  const moveRow = (rowId: string, beforeId: string | null) => {
    patchRows((list) => {
      const moving = list.find((r) => r.id === rowId)!
      const rest = list.filter((r) => r.id !== rowId)
      const idx = beforeId ? rest.findIndex((r) => r.id === beforeId) : rest.length
      rest.splice(idx < 0 ? rest.length : idx, 0, moving)
      return rest
    })
    run(async () => {
      await api.updateRow(rowId, beforeId ? { before_id: beforeId } : { to_end: true })
      await load()
    })
  }

  const selectView = (v: DbView) => {
    setViewId(v.id)
    localStorage.setItem(`weimian.view.${databaseId}`, v.id)
  }
  const addView = async (type: DbView['type']) => {
    setPop(null)
    const name = VIEW_TYPES.find((t) => t.type === type)!.name
    const cfg: ViewConfig = {}
    if (type === 'board') cfg.group_by = allProps.find((p) => p.type === 'select')?.id
    if (type === 'calendar') cfg.date_property = allProps.find((p) => p.type === 'date')?.id
    const v = await run(() => api.createView(databaseId, { name, type, config: cfg }))
    if (v) {
      setDb((d) => (d ? { ...d, views: [...d.views, v] } : d))
      selectView(v)
    }
  }

  const viewProps = {
    view, rows, props, sorted: (config.sorts ?? []).length > 0, updateConfig, createRow, saveProp, deleteProp, addProp,
    rowMenu: (row: Row, anchor: HTMLElement) => setRowMenu({ row, anchor }), moveRow,
  }

  return (
    <DbContext.Provider value={actions}>
      <div className="db">
        <div className="db-toolbar">
          <div className="db-tabs">
            {db.views.map((v) => (
              <button
                key={v.id}
                className={v.id === view.id ? 'active' : ''}
                onClick={(e) => (v.id === view.id && canEdit ? setPop({ kind: 'viewMenu', anchor: e.currentTarget }) : selectView(v))}
              >
                {VIEW_TYPES.find((t) => t.type === v.type)?.icon} {v.name}
              </button>
            ))}
            {canEdit && (
              <button className="muted" title="添加视图" onClick={(e) => setPop({ kind: 'addView', anchor: e.currentTarget })}>
                ＋
              </button>
            )}
          </div>
          <div className="db-tools">
            <input className="db-search" placeholder="搜索…" value={search} onChange={(e) => setSearch(e.target.value)} />
            <button className={(config.filters ?? []).length ? 'on' : ''} onClick={(e) => setPop({ kind: 'filter', anchor: e.currentTarget })}>
              筛选{(config.filters ?? []).length ? ` ${(config.filters ?? []).length}` : ''}
            </button>
            <button className={(config.sorts ?? []).length ? 'on' : ''} onClick={(e) => setPop({ kind: 'sort', anchor: e.currentTarget })}>
              排序{(config.sorts ?? []).length ? ` ${(config.sorts ?? []).length}` : ''}
            </button>
            {view.type === 'board' && <button onClick={(e) => setPop({ kind: 'group', anchor: e.currentTarget })}>分组</button>}
            <button onClick={(e) => setPop({ kind: 'props', anchor: e.currentTarget })}>字段</button>
            {canEdit && (
              <button title="自动化" onClick={() => setAutoOpen(true)}>
                ⚡ 自动化
              </button>
            )}
            <button onClick={(e) => setPop({ kind: 'more', anchor: e.currentTarget })}>⋯</button>
            {canEdit && (
              <button className="btn primary small" onClick={() => createRow()}>
                新建
              </button>
            )}
          </div>
        </div>

        {autoOpen && <AutomationsDialog databaseId={databaseId} props={allProps} onClose={() => setAutoOpen(false)} />}
        {view.type === 'table' && <TableView {...viewProps} />}
        {view.type === 'board' && <BoardView {...viewProps} allProps={allProps} />}
        {view.type === 'calendar' && <CalendarView {...viewProps} allProps={allProps} />}
        {view.type === 'gallery' && <GalleryView {...viewProps} />}
        {view.type === 'list' && <ListView {...viewProps} />}

        {pop?.kind === 'filter' && <FilterEditor anchor={pop.anchor} onClose={() => setPop(null)} props={allProps} filters={config.filters ?? []} onChange={(filters) => updateConfig({ filters })} />}
        {pop?.kind === 'sort' && (
          <SortEditor anchor={pop.anchor} onClose={() => setPop(null)} props={allProps} sorts={config.sorts ?? []} onChange={(sorts) => updateConfig({ sorts })} />
        )}
        {pop?.kind === 'group' && (
          <Popover anchor={pop.anchor} onClose={() => setPop(null)} width={220}>
            <div className="muted small pop-hint">按字段分组</div>
            {allProps.filter((p) => GROUPABLE.has(p.type)).map((p) => (
              <button key={p.id} className={config.group_by === p.id ? 'chosen' : ''} onClick={() => { updateConfig({ group_by: p.id }); setPop(null) }}>
                {TYPE_ICONS[p.type]} {p.name}
              </button>
            ))}
          </Popover>
        )}
        {pop?.kind === 'props' && (
          <Popover anchor={pop.anchor} onClose={() => setPop(null)} width={240}>
            <div className="muted small pop-hint">在此视图中显示的字段</div>
            {allProps.filter((p) => p.type !== 'title').map((p) => (
              <label key={p.id} className="prop-toggle">
                <input
                  type="checkbox"
                  checked={!hidden.has(p.id)}
                  onChange={(e) => updateConfig({ hidden: e.target.checked ? [...hidden].filter((h) => h !== p.id) : [...hidden, p.id] })}
                />
                {TYPE_ICONS[p.type]} {p.name}
              </label>
            ))}
            {canEdit && (
              <button onClick={() => { addProp(); setPop(null) }}>＋ 添加字段</button>
            )}
          </Popover>
        )}
        {pop?.kind === 'addView' && (
          <Popover anchor={pop.anchor} onClose={() => setPop(null)} width={200}>
            {VIEW_TYPES.map((t) => (
              <button key={t.type} onClick={() => addView(t.type)}>
                {t.icon} {t.name}
              </button>
            ))}
          </Popover>
        )}
        {pop?.kind === 'viewMenu' && (
          <Popover anchor={pop.anchor} onClose={() => setPop(null)} width={220}>
            <button
              onClick={async () => {
                setPop(null)
                const name = prompt('视图名称：', view.name)?.trim()
                if (!name) return
                const v = await run(() => api.updateView(view.id, { name }))
                if (v) setDb((d) => (d ? { ...d, views: d.views.map((x) => (x.id === v.id ? v : x)) } : d))
              }}
            >
              ✎ 重命名
            </button>
            <div className="muted small pop-hint">切换为</div>
            {VIEW_TYPES.filter((t) => t.type !== view.type).map((t) => (
              <button
                key={t.type}
                onClick={async () => {
                  setPop(null)
                  const v = await run(() => api.updateView(view.id, { type: t.type }))
                  if (v) setDb((d) => (d ? { ...d, views: d.views.map((x) => (x.id === v.id ? v : x)) } : d))
                }}
              >
                {t.icon} {t.name}
              </button>
            ))}
            {db.views.length > 1 && (
              <button
                className="danger"
                onClick={async () => {
                  setPop(null)
                  if (!confirm(`删除视图「${view.name}」？数据不会被删除。`)) return
                  await run(() => api.deleteView(view.id))
                  setDb((d) => (d ? { ...d, views: d.views.filter((x) => x.id !== view.id) } : d))
                }}
              >
                🗑 删除视图
              </button>
            )}
          </Popover>
        )}
        {pop?.kind === 'more' && (
          <Popover anchor={pop.anchor} onClose={() => setPop(null)} width={200}>
            <button onClick={() => { setPop(null); download(`/api/databases/${databaseId}/export?format=xlsx`) }}>导出为 Excel</button>
            <button onClick={() => { setPop(null); download(`/api/databases/${databaseId}/export?format=csv`) }}>导出为 CSV</button>
            <button onClick={() => { setPop(null); load() }}>刷新</button>
          </Popover>
        )}
        {rowMenu && (
          <Popover anchor={rowMenu.anchor} onClose={() => setRowMenu(null)} width={180}>
            <button onClick={() => { setRowMenu(null); navigate(`/p/${rowMenu.row.id}`) }}>↗ 打开</button>
            <button
              onClick={async () => {
                setRowMenu(null)
                const copy = await run(() => api.duplicateRow(rowMenu.row.id))
                if (copy) load()
              }}
            >
              ⧉ 复制
            </button>
            <button
              className="danger"
              onClick={async () => {
                setRowMenu(null)
                patchRows((list) => list.filter((r) => r.id !== rowMenu.row.id))
                await run(() => api.deleteRow(rowMenu.row.id))
              }}
            >
              🗑 删除
            </button>
          </Popover>
        )}
      </div>
    </DbContext.Provider>
  )
}

function FilterEditor({
  anchor, onClose, props, filters, onChange,
}: { anchor: HTMLElement; onClose: () => void; props: Property[]; filters: ViewFilter[]; onChange: (f: ViewFilter[]) => void }) {
  const set = (i: number, patch: Partial<ViewFilter>) => onChange(filters.map((f, j) => (j === i ? { ...f, ...patch } : f)))
  return (
    <Popover anchor={anchor} onClose={onClose} width={460} className="rule-editor">
      {filters.length === 0 && <div className="muted small pop-hint">还没有筛选条件</div>}
      {filters.map((f, i) => {
        const prop = props.find((p) => p.id === f.property)
        const ops = prop ? opsFor(prop) : []
        return (
          <div key={i} className="rule">
            <select value={f.property} onChange={(e) => {
              const p = props.find((x) => x.id === e.target.value)!
              set(i, { property: p.id, op: opsFor(p)[0], value: undefined })
            }}>
              {props.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
            <select value={f.op} onChange={(e) => set(i, { op: e.target.value })}>
              {ops.map((o) => (
                <option key={o} value={o}>{FILTER_OPS[o].label}</option>
              ))}
            </select>
            {prop && !FILTER_OPS[f.op]?.noValue && <FilterValue prop={prop} value={f.value} onChange={(value) => set(i, { value })} />}
            <button className="icon-btn tiny" onClick={() => onChange(filters.filter((_, j) => j !== i))}>×</button>
          </div>
        )
      })}
      <button
        onClick={() => {
          const p = props[0]
          onChange([...filters, { property: p.id, op: opsFor(p)[0] }])
        }}
      >
        ＋ 添加筛选条件
      </button>
    </Popover>
  )
}

function FilterValue({ prop, value, onChange }: { prop: Property; value: unknown; onChange: (v: unknown) => void }) {
  const { users } = usePages()
  if (prop.type === 'select' || prop.type === 'multi_select') {
    return (
      <select value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)}>
        <option value="">选择…</option>
        {prop.options?.map((o) => (
          <option key={o.id} value={o.id}>{o.name}</option>
        ))}
      </select>
    )
  }
  if (prop.type === 'person' || prop.type === 'created_by') {
    return (
      <select value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)}>
        <option value="">选择…</option>
        {[...users.values()].map((u) => (
          <option key={u.id} value={u.id}>{u.name}</option>
        ))}
      </select>
    )
  }
  const type = prop.type === 'number' ? 'number' : prop.type === 'date' || prop.type.endsWith('_time') ? 'date' : 'text'
  return <input type={type} placeholder="值" value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)} />
}

function SortEditor({
  anchor, onClose, props, sorts, onChange,
}: {
  anchor: HTMLElement
  onClose: () => void
  props: Property[]
  sorts: NonNullable<ViewConfig['sorts']>
  onChange: (s: NonNullable<ViewConfig['sorts']>) => void
}) {
  return (
    <Popover anchor={anchor} onClose={onClose} width={340} className="rule-editor">
      {sorts.length === 0 && <div className="muted small pop-hint">按记录的手动顺序显示</div>}
      {sorts.map((s, i) => (
        <div key={i} className="rule">
          <select value={s.property} onChange={(e) => onChange(sorts.map((x, j) => (j === i ? { ...x, property: e.target.value } : x)))}>
            {props.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
          <select value={s.direction} onChange={(e) => onChange(sorts.map((x, j) => (j === i ? { ...x, direction: e.target.value as 'asc' | 'desc' } : x)))}>
            <option value="asc">升序</option>
            <option value="desc">降序</option>
          </select>
          <button className="icon-btn tiny" onClick={() => onChange(sorts.filter((_, j) => j !== i))}>×</button>
        </div>
      ))}
      <button onClick={() => onChange([...sorts, { property: props[0].id, direction: 'asc' }])}>＋ 添加排序</button>
    </Popover>
  )
}
