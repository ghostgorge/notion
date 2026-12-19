import { useState } from 'react'
import type { Property, PropType, SelectOption } from '../lib/api'
import { usePages } from '../lib/pages'
import { pageTitle } from '../lib/util'
import { useDb } from './context'
import { FORMULA_HELP, compile } from './formula'
import Popover from './Popover'
import { ADDABLE_TYPES, COLORS, TYPE_ICONS, TYPE_NAMES } from './values'

const COLOR_NAMES: Record<string, string> = { gray: '灰', brown: '棕', orange: '橙', yellow: '黄', green: '绿', blue: '蓝', purple: '紫', pink: '粉', red: '红' }
const newOptionId = () => `o_${Math.random().toString(16).slice(2, 10)}`

/** 字段设置：改名、类型、选项、关联、公式，以及排序 / 隐藏 / 删除。 */
export default function PropertyEditor({
  prop,
  anchor,
  onClose,
  onSave,
  onDelete,
  onSort,
  onHide,
}: {
  prop: Property
  anchor: HTMLElement | null
  onClose: () => void
  onSave: (p: Property) => void
  onDelete?: () => void
  onSort?: (dir: 'asc' | 'desc') => void
  onHide?: () => void
}) {
  const { ctx, canEdit } = useDb()
  const { pages } = usePages()
  const [draft, setDraft] = useState<Property>(prop)
  const isTitle = prop.type === 'title'
  const databases = pages.filter((p) => p.kind === 'database')
  const relations = ctx.db.schema.properties.filter((p) => p.type === 'relation')
  const targetSchema = draft.relation ? ctx.db.related[draft.relation]?.schema : null
  const formulaError = draft.type === 'formula' && draft.expression ? compile(draft.expression) : null

  const close = () => {
    if (canEdit && JSON.stringify(draft) !== JSON.stringify(prop)) onSave(draft)
    onClose()
  }

  const setType = (type: PropType) => {
    const next: Property = { id: draft.id, name: draft.name, type }
    if (type === 'select' || type === 'multi_select') next.options = draft.options ?? []
    if (type === 'relation') next.database_id = databases[0]?.id
    if (type === 'rollup') {
      next.relation = relations[0]?.id
      next.fn = 'count'
    }
    if (type === 'formula') next.expression = ''
    setDraft(next)
  }

  const setOption = (i: number, patch: Partial<SelectOption>) =>
    setDraft({ ...draft, options: draft.options!.map((o, j) => (j === i ? { ...o, ...patch } : o)) })

  return (
    <Popover anchor={anchor} onClose={close} width={290} className="prop-editor">
      <input
        className="pop-search"
        value={draft.name}
        disabled={!canEdit}
        autoFocus
        onChange={(e) => setDraft({ ...draft, name: e.target.value })}
        onKeyDown={(e) => e.key === 'Enter' && close()}
      />
      {canEdit && !isTitle && (
        <label className="prop-row">
          类型
          <select value={draft.type} onChange={(e) => setType(e.target.value as PropType)}>
            {ADDABLE_TYPES.map((t) => (
              <option key={t} value={t}>
                {TYPE_ICONS[t]} {TYPE_NAMES[t]}
              </option>
            ))}
          </select>
        </label>
      )}

      {canEdit && draft.type === 'number' && (
        <label className="prop-row">
          格式
          <select value={draft.format ?? 'number'} onChange={(e) => setDraft({ ...draft, format: e.target.value as Property['format'] })}>
            <option value="number">数字</option>
            <option value="percent">百分比</option>
            <option value="currency">金额（¥）</option>
          </select>
        </label>
      )}

      {canEdit && (draft.type === 'select' || draft.type === 'multi_select') && (
        <div className="prop-options">
          <div className="muted small">选项</div>
          {draft.options!.map((o, i) => (
            <div key={o.id} className="prop-option">
              <select className={`opt opt-${o.color}`} value={o.color} onChange={(e) => setOption(i, { color: e.target.value })} title="颜色">
                {COLORS.map((c) => (
                  <option key={c} value={c}>
                    {COLOR_NAMES[c]}
                  </option>
                ))}
              </select>
              <input value={o.name} onChange={(e) => setOption(i, { name: e.target.value })} />
              <button className="icon-btn tiny" title="删除选项" onClick={() => setDraft({ ...draft, options: draft.options!.filter((_, j) => j !== i) })}>
                ×
              </button>
            </div>
          ))}
          <button
            className="btn small"
            onClick={() =>
              setDraft({
                ...draft,
                options: [...draft.options!, { id: newOptionId(), name: `选项 ${draft.options!.length + 1}`, color: COLORS[draft.options!.length % COLORS.length] }],
              })
            }
          >
            ＋ 添加选项
          </button>
        </div>
      )}

      {canEdit && draft.type === 'relation' && (
        <label className="prop-row">
          关联到
          <select value={draft.database_id ?? ''} onChange={(e) => setDraft({ ...draft, database_id: e.target.value })}>
            {databases.map((d) => (
              <option key={d.id} value={d.id}>
                {d.icon ?? '🗃'} {pageTitle(d.title)}
              </option>
            ))}
          </select>
        </label>
      )}

      {canEdit && draft.type === 'rollup' && (
        <>
          {relations.length === 0 && <div className="muted small pop-hint">请先添加一个「关联」字段</div>}
          <label className="prop-row">
            关联字段
            <select value={draft.relation ?? ''} onChange={(e) => setDraft({ ...draft, relation: e.target.value, target: undefined })}>
              {relations.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
          </label>
          <label className="prop-row">
            计算
            <select value={draft.fn ?? 'count'} onChange={(e) => setDraft({ ...draft, fn: e.target.value as Property['fn'] })}>
              <option value="count">计数</option>
              <option value="sum">求和</option>
              <option value="avg">平均值</option>
              <option value="min">最小值</option>
              <option value="max">最大值</option>
              <option value="show">显示原值</option>
            </select>
          </label>
          {draft.fn !== 'count' && (
            <label className="prop-row">
              目标字段
              <select value={draft.target ?? ''} onChange={(e) => setDraft({ ...draft, target: e.target.value })}>
                <option value="">请选择</option>
                {targetSchema?.properties.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {draft.relation && !targetSchema && <div className="muted small pop-hint">保存后即可选择目标字段</div>}
        </>
      )}

      {canEdit && draft.type === 'formula' && (
        <div className="prop-formula">
          <textarea
            rows={3}
            placeholder='例如：prop("单价") * prop("数量")'
            value={draft.expression ?? ''}
            onChange={(e) => setDraft({ ...draft, expression: e.target.value })}
          />
          {formulaError instanceof Error && <div className="form-error small">{formulaError.message}</div>}
          <pre className="formula-help">{FORMULA_HELP}</pre>
        </div>
      )}

      <div className="pop-divider" />
      {onSort && (
        <>
          <button onClick={() => { onSort('asc'); onClose() }}>↑ 升序排列</button>
          <button onClick={() => { onSort('desc'); onClose() }}>↓ 降序排列</button>
        </>
      )}
      {onHide && !isTitle && <button onClick={() => { onHide(); onClose() }}>👁 在此视图中隐藏</button>}
      {canEdit && onDelete && !isTitle && (
        <button
          className="danger"
          onClick={() => {
            if (confirm(`删除字段「${prop.name}」？所有记录中这个字段的值都会丢失。`)) {
              onDelete()
              onClose()
            }
          }}
        >
          🗑 删除字段
        </button>
      )}
    </Popover>
  )
}
