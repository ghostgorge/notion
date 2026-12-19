// 字段值的计算、显示、筛选、排序与分组。
import type { Database, Property, Row, User, ViewConfig, ViewFilter } from '../lib/api'
import { compile, evaluate, toText, type FValue } from './formula'

export const TYPE_NAMES: Record<string, string> = {
  title: '标题', text: '文本', number: '数字', url: '链接', checkbox: '复选框', select: '单选', multi_select: '多选',
  date: '日期', person: '成员', relation: '关联', rollup: '汇总', formula: '公式',
  created_time: '创建时间', updated_time: '更新时间', created_by: '创建人',
}
export const TYPE_ICONS: Record<string, string> = {
  title: 'Aa', text: '≡', number: '#', url: '🔗', checkbox: '☑', select: '◉', multi_select: '☰', date: '📅',
  person: '👤', relation: '↗', rollup: 'Σ', formula: 'ƒ', created_time: '🕒', updated_time: '🕘', created_by: '👤',
}
export const ADDABLE_TYPES = ['text', 'number', 'select', 'multi_select', 'date', 'person', 'checkbox', 'url', 'relation', 'rollup', 'formula', 'created_time', 'updated_time', 'created_by']
export const COLORS = ['gray', 'brown', 'orange', 'yellow', 'green', 'blue', 'purple', 'pink', 'red']
export const COMPUTED = new Set(['rollup', 'formula', 'created_time', 'updated_time', 'created_by'])

export interface Ctx {
  db: Database
  users: Map<string, User>
}

export const rawValue = (row: Row, prop: Property): unknown => {
  switch (prop.type) {
    case 'title':
      return row.title
    case 'created_time':
      return row.created_at
    case 'updated_time':
      return row.updated_at
    case 'created_by':
      return row.created_by ? [row.created_by] : []
    default:
      return row.properties[prop.id]
  }
}

const optionName = (prop: Property, id: unknown) => prop.options?.find((o) => o.id === id)?.name ?? ''

/** 关联字段指向的记录。 */
export function relatedRows(ctx: Ctx, prop: Property, row: Row) {
  const info = ctx.db.related[prop.id]
  const ids = (row.properties[prop.id] as string[] | undefined) ?? []
  if (!info) return []
  const map = new Map(info.rows.map((r) => [r.id, r]))
  return ids.map((id) => map.get(id)).filter((r): r is NonNullable<typeof r> => !!r)
}

/** 把字段值转换为公式 / 汇总可用的值。 */
export function formulaValue(ctx: Ctx, row: Row, prop: Property, depth = 0): FValue {
  if (depth > 8) return null
  const v = rawValue(row, prop)
  switch (prop.type) {
    case 'title':
    case 'text':
    case 'url':
      return (v as string) ?? ''
    case 'number':
      return typeof v === 'number' ? v : null
    case 'checkbox':
      return !!v
    case 'select':
      return optionName(prop, v)
    case 'multi_select':
      return ((v as string[]) ?? []).map((id) => optionName(prop, id))
    case 'date':
    case 'created_time':
    case 'updated_time':
      return v ? new Date((v as string).length === 10 ? `${v}T00:00:00` : (v as string)) : null
    case 'person':
    case 'created_by':
      return ((v as string[]) ?? []).map((id) => ctx.users.get(id)?.name ?? '')
    case 'relation':
      return relatedRows(ctx, prop, row).map((r) => r.title)
    case 'formula': {
      if (!prop.expression) return null
      const tree = compile(prop.expression)
      if (tree instanceof Error) return `错误：${tree.message}`
      try {
        return evaluate(tree, (name) => {
          const p = ctx.db.schema.properties.find((x) => x.name === name)
          if (!p) throw new Error(`没有名为「${name}」的字段`)
          if (p.id === prop.id) throw new Error('公式不能引用自己')
          return formulaValue(ctx, row, p, depth + 1)
        })
      } catch (err) {
        return `错误：${err instanceof Error ? err.message : err}`
      }
    }
    case 'rollup':
      return rollupValue(ctx, row, prop, depth)
  }
  return null
}

function rollupValue(ctx: Ctx, row: Row, prop: Property, depth: number): FValue {
  const rel = ctx.db.schema.properties.find((p) => p.id === prop.relation && p.type === 'relation')
  if (!rel) return null
  const info = ctx.db.related[rel.id]
  const targets = relatedRows(ctx, rel, row)
  const fn = prop.fn ?? 'count'
  if (fn === 'count') return targets.length
  const targetProp = info?.schema?.properties.find((p) => p.id === prop.target)
  if (!targetProp || !info?.schema) return null
  const subCtx: Ctx = { db: { ...ctx.db, schema: info.schema, related: {} }, users: ctx.users }
  const values = targets.map((t) =>
    formulaValue(subCtx, { ...t, position: 0, created_at: '', updated_at: '', created_by: null, updated_by: null }, targetProp, depth + 1),
  )
  if (fn === 'show') return values.flat().map(toText).filter(Boolean)
  const nums = values.flat().map((v) => (typeof v === 'number' ? v : Number(v))).filter((n) => !isNaN(n))
  if (!nums.length) return null
  if (fn === 'sum') return nums.reduce((a, b) => a + b, 0)
  if (fn === 'avg') return Math.round((nums.reduce((a, b) => a + b, 0) / nums.length) * 100) / 100
  if (fn === 'min') return Math.min(...nums)
  if (fn === 'max') return Math.max(...nums)
  return null
}

/** 用于显示、搜索、筛选的文字。 */
export function displayText(ctx: Ctx, row: Row, prop: Property): string {
  const v = rawValue(row, prop)
  switch (prop.type) {
    case 'created_time':
    case 'updated_time':
      return v ? new Date(v as string).toLocaleString('zh-CN', { hour12: false }).slice(0, -3) : ''
    case 'date':
      return v ? (v as string).replace('T', ' ') : ''
    case 'checkbox':
      return v ? '是' : '否'
    case 'number':
      return typeof v === 'number' ? formatNumber(v, prop) : ''
    default:
      return toText(formulaValue(ctx, row, prop))
  }
}

export function formatNumber(v: number, prop: Property): string {
  if (prop.format === 'percent') return `${v}%`
  if (prop.format === 'currency') return `¥${v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
  return v.toLocaleString('zh-CN', { maximumFractionDigits: 6 })
}

// ------------------------------------------------------------------ 筛选

export const FILTER_OPS: Record<string, { label: string; types?: string[]; noValue?: boolean }> = {
  contains: { label: '包含' },
  not_contains: { label: '不包含' },
  eq: { label: '等于' },
  neq: { label: '不等于' },
  gt: { label: '大于', types: ['number', 'date', 'created_time', 'updated_time', 'formula', 'rollup'] },
  lt: { label: '小于', types: ['number', 'date', 'created_time', 'updated_time', 'formula', 'rollup'] },
  empty: { label: '为空', noValue: true },
  not_empty: { label: '不为空', noValue: true },
  checked: { label: '已勾选', types: ['checkbox'], noValue: true },
  unchecked: { label: '未勾选', types: ['checkbox'], noValue: true },
}

export function opsFor(prop: Property): string[] {
  if (prop.type === 'checkbox') return ['checked', 'unchecked']
  return Object.entries(FILTER_OPS)
    .filter(([, o]) => !o.types || o.types.includes(prop.type))
    .filter(([k]) => !(k === 'checked' || k === 'unchecked'))
    .map(([k]) => k)
}

function matches(ctx: Ctx, row: Row, prop: Property, f: ViewFilter): boolean {
  const raw = rawValue(row, prop)
  const text = displayText(ctx, row, prop).toLowerCase()
  const val = f.value
  const isEmpty = raw === null || raw === undefined || raw === '' || (Array.isArray(raw) && raw.length === 0)
  switch (f.op) {
    case 'empty':
      return prop.type === 'formula' || prop.type === 'rollup' ? text === '' : isEmpty
    case 'not_empty':
      return prop.type === 'formula' || prop.type === 'rollup' ? text !== '' : !isEmpty
    case 'checked':
      return !!raw
    case 'unchecked':
      return !raw
  }
  if (val === undefined || val === null || val === '') return true
  if (prop.type === 'select' || prop.type === 'multi_select' || prop.type === 'person') {
    const ids = Array.isArray(raw) ? (raw as string[]) : raw ? [raw as string] : []
    const has = ids.includes(val as string)
    if (f.op === 'eq' || f.op === 'contains') return has
    if (f.op === 'neq' || f.op === 'not_contains') return !has
  }
  const s = String(val).toLowerCase()
  if (f.op === 'contains') return text.includes(s)
  if (f.op === 'not_contains') return !text.includes(s)
  if (f.op === 'eq') return text === s
  if (f.op === 'neq') return text !== s
  const cmp = compareValues(sortKey(ctx, row, prop), prop.type === 'number' || prop.type === 'rollup' || prop.type === 'formula' ? Number(val) : String(val))
  if (f.op === 'gt') return cmp > 0
  if (f.op === 'lt') return cmp < 0
  return true
}

function sortKey(ctx: Ctx, row: Row, prop: Property): string | number | null {
  const raw = rawValue(row, prop)
  if (prop.type === 'number') return typeof raw === 'number' ? raw : null
  if (prop.type === 'checkbox') return raw ? 1 : 0
  if (prop.type === 'date' || prop.type === 'created_time' || prop.type === 'updated_time') return (raw as string) || null
  if (prop.type === 'select') {
    const idx = prop.options?.findIndex((o) => o.id === raw) ?? -1
    return idx < 0 ? null : idx
  }
  if (prop.type === 'formula' || prop.type === 'rollup') {
    const v = formulaValue(ctx, row, prop)
    if (typeof v === 'number') return v
    if (v instanceof Date) return v.toISOString()
    return toText(v) || null
  }
  return displayText(ctx, row, prop) || null
}

function compareValues(a: string | number | null, b: string | number | null): number {
  if (a === null && b === null) return 0
  if (a === null) return 1 // 空值排在最后
  if (b === null) return -1
  if (typeof a === 'number' && typeof b === 'number') return a - b
  return String(a).localeCompare(String(b), 'zh-CN', { numeric: true })
}

/** 应用视图的筛选、排序与快速搜索。 */
export function visibleRows(ctx: Ctx, config: ViewConfig, search = ''): Row[] {
  const props = new Map(ctx.db.schema.properties.map((p) => [p.id, p]))
  let rows = ctx.db.rows.filter((row) =>
    (config.filters ?? []).every((f) => {
      const prop = props.get(f.property)
      return !prop || matches(ctx, row, prop, f)
    }),
  )
  const q = search.trim().toLowerCase()
  if (q) rows = rows.filter((row) => ctx.db.schema.properties.some((p) => displayText(ctx, row, p).toLowerCase().includes(q)))
  const sorts = (config.sorts ?? []).filter((s) => props.has(s.property))
  if (sorts.length) {
    rows = [...rows].sort((a, b) => {
      for (const s of sorts) {
        const p = props.get(s.property)!
        const ka = sortKey(ctx, a, p)
        const kb = sortKey(ctx, b, p)
        let c = compareValues(ka, kb)
        if (ka !== null && kb !== null && s.direction === 'desc') c = -c
        if (c) return c
      }
      return a.position - b.position
    })
  }
  return rows
}

/** 看板分组：按单选 / 多选 / 成员 / 复选框字段。 */
export interface Group {
  key: string | null
  label: string
  color?: string
  rows: Row[]
}

export function groupRows(ctx: Ctx, prop: Property, rows: Row[]): Group[] {
  if (prop.type === 'checkbox') {
    return [
      { key: 'false', label: '未勾选', rows: rows.filter((r) => !r.properties[prop.id]) },
      { key: 'true', label: '已勾选', rows: rows.filter((r) => !!r.properties[prop.id]) },
    ]
  }
  const groups: Group[] = [{ key: null, label: `无${prop.name}`, rows: [] }]
  if (prop.type === 'select' || prop.type === 'multi_select') {
    prop.options?.forEach((o) => groups.push({ key: o.id, label: o.name, color: o.color, rows: [] }))
  } else if (prop.type === 'person') {
    const seen = new Set<string>()
    rows.forEach((r) => ((r.properties[prop.id] as string[]) ?? []).forEach((id) => seen.add(id)))
    seen.forEach((id) => groups.push({ key: id, label: ctx.users.get(id)?.name ?? '（已删除）', rows: [] }))
  }
  const byKey = new Map(groups.map((g) => [g.key, g]))
  for (const r of rows) {
    const v = r.properties[prop.id]
    const keys = Array.isArray(v) ? (v as string[]) : v ? [v as string] : []
    const hit = keys.filter((k) => byKey.has(k))
    if (!hit.length) byKey.get(null)!.rows.push(r)
    else hit.forEach((k) => byKey.get(k)!.rows.push(r))
  }
  return groups
}

export const GROUPABLE = new Set(['select', 'multi_select', 'person', 'checkbox'])
