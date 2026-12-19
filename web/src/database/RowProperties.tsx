import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, atLeast, type Database, type Property, type Row } from '../lib/api'
import { usePages } from '../lib/pages'
import { pageTitle } from '../lib/util'
import Cell from './Cell'
import { DbContext, type DbActions, type RowPatch } from './context'
import PropertyEditor from './PropertyEditor'
import { TYPE_ICONS } from './values'

/** 数据库记录页面顶部的字段面板。 */
export default function RowProperties({ rowId, databaseId, onTitle }: { rowId: string; databaseId: string; onTitle?: (t: string) => void }) {
  const [db, setDb] = useState<Database | null>(null)
  const [editing, setEditing] = useState<{ prop: Property; anchor: HTMLElement } | null>(null)
  const { users } = usePages()
  const onTitleRef = useRef(onTitle)
  onTitleRef.current = onTitle

  const load = useCallback(() => api.database(databaseId).then(setDb).catch(() => setDb(null)), [databaseId])
  useEffect(() => {
    load()
  }, [load])

  const updateRow = useCallback((row: Row, patch: RowPatch) => {
    setDb((d) => (d ? { ...d, rows: d.rows.map((r) => (r.id === row.id ? { ...r, properties: { ...r.properties, ...(patch.properties ?? {}) } } : r)) } : d))
    if (patch.title !== undefined) onTitleRef.current?.(patch.title)
    api.updateRow(row.id, patch).catch((err) => alert(err instanceof Error ? err.message : '保存失败'))
  }, [])

  const actions: DbActions | null = useMemo(() => {
    if (!db) return null
    return {
      ctx: { db, users },
      canEdit: atLeast(db.my_level, 'edit'),
      updateRow,
      addOption: async (prop, name) => {
        const option = { id: `o_${Math.random().toString(16).slice(2, 10)}`, name, color: 'gray' }
        const properties = db.schema.properties.map((p) => (p.id === prop.id ? { ...p, options: [...(p.options ?? []), option] } : p))
        const res = await api.putSchema(databaseId, properties)
        setDb((d) => (d ? { ...d, schema: res.schema } : d))
        return option.id
      },
      openRow: () => {},
    }
  }, [db, users, updateRow, databaseId])

  if (!db || !actions) return null
  const row = db.rows.find((r) => r.id === rowId)
  if (!row) return null
  const props = db.schema.properties.filter((p) => p.type !== 'title')

  return (
    <DbContext.Provider value={actions}>
      <div className="row-props">
        <div className="row-props-db muted small">
          属于数据库 <Link to={`/p/${databaseId}`}>{db.page.icon ?? '🗃'} {pageTitle(db.page.title)}</Link>
        </div>
        {props.map((prop) => (
          <div key={prop.id} className="row-prop">
            <button className="row-prop-name" onClick={(e) => setEditing({ prop, anchor: e.currentTarget })}>
              <span className="th-icon">{TYPE_ICONS[prop.type]}</span>
              {prop.name}
            </button>
            <div className="row-prop-value">
              <Cell prop={prop} row={row} wrap />
            </div>
          </div>
        ))}
      </div>
      {editing && (
        <PropertyEditor
          prop={editing.prop}
          anchor={editing.anchor}
          onClose={() => setEditing(null)}
          onSave={async (p) => {
            const res = await api.putSchema(databaseId, db.schema.properties.map((x) => (x.id === p.id ? p : x)))
            setDb((d) => (d ? { ...d, schema: res.schema } : d))
            load()
          }}
        />
      )}
    </DbContext.Provider>
  )
}
