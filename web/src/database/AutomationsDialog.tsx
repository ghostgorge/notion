import { useEffect, useState } from 'react'
import { api, type Automation, type AutomationAction, type AutomationBody, type AutomationCondition, type Property } from '../lib/api'
import { usePages } from '../lib/pages'
import { relativeTime } from '../lib/util'
import Modal from '../components/Modal'
import { COMPUTED } from './values'

const OPS: Record<string, string> = {
  eq: '等于',
  neq: '不等于',
  contains: '包含',
  not_contains: '不包含',
  empty: '为空',
  not_empty: '不为空',
  gt: '大于',
  lt: '小于',
  checked: '已勾选',
  unchecked: '未勾选',
}
const NO_VALUE = new Set(['empty', 'not_empty', 'checked', 'unchecked'])

function opsFor(p?: Property): string[] {
  if (!p) return []
  if (p.type === 'checkbox') return ['checked', 'unchecked']
  if (p.type === 'number' || p.type === 'date') return ['eq', 'neq', 'gt', 'lt', 'empty', 'not_empty']
  if (p.type === 'select' || p.type === 'person' || p.type === 'multi_select') return ['eq', 'neq', 'empty', 'not_empty']
  return ['eq', 'neq', 'contains', 'not_contains', 'empty', 'not_empty']
}

function ValueInput({ prop, value, onChange, forAction = false }: { prop?: Property; value: unknown; onChange: (v: unknown) => void; forAction?: boolean }) {
  const { users } = usePages()
  if (!prop) return null
  const str = value === undefined || value === null ? '' : String(Array.isArray(value) ? value[0] ?? '' : value)
  if (prop.type === 'select' || prop.type === 'multi_select') {
    return (
      <select value={str} onChange={(e) => onChange(prop.type === 'multi_select' && forAction ? (e.target.value ? [e.target.value] : []) : e.target.value)}>
        <option value="">（空）</option>
        {(prop.options ?? []).map((o) => (
          <option key={o.id} value={o.id}>
            {o.name}
          </option>
        ))}
      </select>
    )
  }
  if (prop.type === 'person') {
    const list = [...users.values()]
    return (
      <select value={value === '{{actor}}' ? '{{actor}}' : str} onChange={(e) => onChange(forAction ? (e.target.value === '{{actor}}' ? '{{actor}}' : e.target.value ? [e.target.value] : []) : e.target.value)}>
        <option value="">（空）</option>
        {forAction && <option value="{{actor}}">触发人</option>}
        {list.map((u) => (
          <option key={u.id} value={u.id}>
            {u.name}
          </option>
        ))}
      </select>
    )
  }
  if (prop.type === 'checkbox') {
    return (
      <select value={value === true ? 'true' : 'false'} onChange={(e) => onChange(e.target.value === 'true')}>
        <option value="true">勾选</option>
        <option value="false">取消勾选</option>
      </select>
    )
  }
  if (prop.type === 'date') {
    const special = value === '{{today}}' || value === '{{now}}'
    return (
      <span className="auto-date">
        {forAction && (
          <select value={special ? String(value) : 'fixed'} onChange={(e) => onChange(e.target.value === 'fixed' ? '' : e.target.value)}>
            <option value="{{today}}">当天日期</option>
            <option value="{{now}}">当前时间</option>
            <option value="fixed">指定日期</option>
          </select>
        )}
        {!special && <input type="date" value={str.slice(0, 10)} onChange={(e) => onChange(e.target.value)} />}
      </span>
    )
  }
  return (
    <input
      type={prop.type === 'number' ? 'number' : 'text'}
      value={str}
      placeholder="值"
      onChange={(e) => onChange(prop.type === 'number' && e.target.value !== '' ? Number(e.target.value) : e.target.value)}
    />
  )
}

function emptyRule(props: Property[]): AutomationBody {
  const status = props.find((p) => p.type === 'select')
  return {
    name: '新的自动化',
    enabled: true,
    trigger: status ? { type: 'property_changed', property: status.id } : { type: 'row_created' },
    conditions: [],
    actions: [{ type: 'notify', users: [], message: '「{{title}}」有更新' }],
  }
}

function RuleEditor({ props, initial, onSave, onCancel }: { props: Property[]; initial: AutomationBody; onSave: (b: AutomationBody) => Promise<void>; onCancel: () => void }) {
  const { users } = usePages()
  const [rule, setRule] = useState<AutomationBody>(initial)
  const [error, setError] = useState('')
  const byId = new Map(props.map((p) => [p.id, p]))
  const settable = props.filter((p) => !COMPUTED.has(p.type))
  const people = props.filter((p) => p.type === 'person')

  const setCond = (i: number, c: Partial<AutomationCondition>) =>
    setRule({ ...rule, conditions: rule.conditions.map((x, j) => (j === i ? { ...x, ...c } : x)) })
  const setAction = (i: number, a: Partial<AutomationAction>) =>
    setRule({ ...rule, actions: rule.actions.map((x, j) => (j === i ? { ...x, ...a } : x)) })

  const save = async () => {
    setError('')
    try {
      await onSave(rule)
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    }
  }

  const trigProp = rule.trigger.property ? byId.get(rule.trigger.property) : undefined

  return (
    <div className="auto-editor">
      <label className="auto-name">
        名称
        <input value={rule.name} maxLength={200} onChange={(e) => setRule({ ...rule, name: e.target.value })} />
      </label>

      <section>
        <h4>当</h4>
        <div className="auto-line">
          <select
            value={rule.trigger.type}
            onChange={(e) =>
              setRule({ ...rule, trigger: e.target.value === 'row_created' ? { type: 'row_created' } : { type: 'property_changed', property: settable[0]?.id } })
            }
          >
            <option value="row_created">新建记录时</option>
            <option value="property_changed">字段被修改时</option>
          </select>
          {rule.trigger.type === 'property_changed' && (
            <>
              <select value={rule.trigger.property ?? ''} onChange={(e) => setRule({ ...rule, trigger: { type: 'property_changed', property: e.target.value } })}>
                {settable.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              <span className="muted">变为</span>
              {trigProp && (
                <ValueInput
                  prop={trigProp}
                  value={rule.trigger.to}
                  onChange={(v) => setRule({ ...rule, trigger: { ...rule.trigger, to: Array.isArray(v) ? v[0] : v } })}
                />
              )}
              <span className="muted small">（留空表示任意值）</span>
            </>
          )}
        </div>
      </section>

      <section>
        <h4>并且满足</h4>
        {rule.conditions.length === 0 && <div className="muted small">无附加条件</div>}
        {rule.conditions.map((c, i) => {
          const p = byId.get(c.property)
          return (
            <div key={i} className="auto-line">
              <select value={c.property} onChange={(e) => setCond(i, { property: e.target.value, op: opsFor(byId.get(e.target.value))[0], value: undefined })}>
                {props.filter((x) => !['rollup', 'formula', 'relation'].includes(x.type)).map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </select>
              <select value={c.op} onChange={(e) => setCond(i, { op: e.target.value })}>
                {opsFor(p).map((o) => (
                  <option key={o} value={o}>
                    {OPS[o]}
                  </option>
                ))}
              </select>
              {!NO_VALUE.has(c.op) && <ValueInput prop={p} value={c.value} onChange={(v) => setCond(i, { value: v })} />}
              <button className="icon-btn tiny" onClick={() => setRule({ ...rule, conditions: rule.conditions.filter((_, j) => j !== i) })}>
                ✕
              </button>
            </div>
          )
        })}
        <button
          className="btn small ghost"
          onClick={() => {
            const p = props[0]
            setRule({ ...rule, conditions: [...rule.conditions, { property: p.id, op: opsFor(p)[0] }] })
          }}
        >
          ＋ 添加条件
        </button>
      </section>

      <section>
        <h4>就</h4>
        {rule.actions.map((a, i) => (
          <div key={i} className="auto-action">
            <div className="auto-line">
              <select
                value={a.type}
                onChange={(e) => {
                  const t = e.target.value as AutomationAction['type']
                  const next: AutomationAction =
                    t === 'set_property' ? { type: t, property: settable[0]?.id } : t === 'notify' ? { type: t, users: [], message: '「{{title}}」有更新' } : { type: t, url: '' }
                  setRule({ ...rule, actions: rule.actions.map((x, j) => (j === i ? next : x)) })
                }}
              >
                <option value="set_property">修改字段</option>
                <option value="notify">发送通知</option>
                <option value="webhook">推送到外部系统</option>
              </select>
              {a.type === 'set_property' && (
                <>
                  <select value={a.property} onChange={(e) => setAction(i, { property: e.target.value, value: undefined })}>
                    {settable.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                  <span className="muted">设为</span>
                  <ValueInput forAction prop={a.property ? byId.get(a.property) : undefined} value={a.value} onChange={(v) => setAction(i, { value: v })} />
                </>
              )}
              {a.type === 'webhook' && (
                <input className="grow" placeholder="https://内网系统地址/接收" value={a.url ?? ''} onChange={(e) => setAction(i, { url: e.target.value })} />
              )}
              {rule.actions.length > 1 && (
                <button className="icon-btn tiny" onClick={() => setRule({ ...rule, actions: rule.actions.filter((_, j) => j !== i) })}>
                  ✕
                </button>
              )}
            </div>
            {a.type === 'notify' && (
              <div className="auto-notify">
                <div className="auto-line wrap">
                  <span className="muted">通知</span>
                  {people.length > 0 && (
                    <select value={a.person_property ?? ''} onChange={(e) => setAction(i, { person_property: e.target.value || undefined })}>
                      <option value="">（不按字段）</option>
                      {people.map((p) => (
                        <option key={p.id} value={p.id}>
                          字段「{p.name}」中的成员
                        </option>
                      ))}
                    </select>
                  )}
                  <select
                    value=""
                    onChange={(e) => e.target.value && setAction(i, { users: [...new Set([...(a.users ?? []), e.target.value])] })}
                  >
                    <option value="">＋ 指定成员</option>
                    {[...users.values()].map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name}
                      </option>
                    ))}
                  </select>
                  {(a.users ?? []).map((uid) => (
                    <span key={uid} className="chip">
                      {users.get(uid)?.name ?? '成员'}
                      <button onClick={() => setAction(i, { users: (a.users ?? []).filter((x) => x !== uid) })}>✕</button>
                    </span>
                  ))}
                </div>
                <input value={a.message ?? ''} placeholder="通知内容，可使用 {{title}} {{actor}} {{database}}" onChange={(e) => setAction(i, { message: e.target.value })} />
              </div>
            )}
          </div>
        ))}
        {rule.actions.length < 10 && (
          <button className="btn small ghost" onClick={() => setRule({ ...rule, actions: [...rule.actions, { type: 'notify', users: [], message: '「{{title}}」有更新' }] })}>
            ＋ 添加动作
          </button>
        )}
      </section>

      {error && <div className="form-error">{error}</div>}
      <div className="form-actions">
        <button className="btn" onClick={onCancel}>
          取消
        </button>
        <button className="btn primary" onClick={save}>
          保存
        </button>
      </div>
    </div>
  )
}

function summary(rule: Automation, props: Property[]): string {
  const byId = new Map(props.map((p) => [p.id, p]))
  const when = rule.trigger.type === 'row_created' ? '新建记录时' : `「${byId.get(rule.trigger.property ?? '')?.name ?? '?'}」被修改时`
  const acts = rule.actions
    .map((a) => (a.type === 'set_property' ? `修改「${byId.get(a.property ?? '')?.name ?? '?'}」` : a.type === 'notify' ? '发送通知' : '推送到外部系统'))
    .join('、')
  return `${when} → ${acts}`
}

export default function AutomationsDialog({ databaseId, props, onClose }: { databaseId: string; props: Property[]; onClose: () => void }) {
  const [rules, setRules] = useState<Automation[] | null>(null)
  const [editing, setEditing] = useState<{ id: string | null; body: AutomationBody } | null>(null)
  const [error, setError] = useState('')

  const load = () =>
    api
      .automations(databaseId)
      .then(setRules)
      .catch((err) => setError(err instanceof Error ? err.message : '加载失败'))
  useEffect(() => {
    load()
  }, [databaseId])

  const save = async (body: AutomationBody) => {
    if (editing?.id) await api.updateAutomation(editing.id, body)
    else await api.createAutomation(databaseId, body)
    setEditing(null)
    load()
  }

  const toggle = async (r: Automation) => {
    await api.updateAutomation(r.id, { name: r.name, enabled: !r.enabled, trigger: r.trigger, conditions: r.conditions, actions: r.actions })
    load()
  }

  const remove = async (r: Automation) => {
    if (!confirm(`删除自动化「${r.name}」？`)) return
    await api.deleteAutomation(r.id)
    load()
  }

  return (
    <Modal title="⚡ 自动化" onClose={onClose} width={780}>
      {editing ? (
        <RuleEditor props={props} initial={editing.body} onSave={save} onCancel={() => setEditing(null)} />
      ) : (
        <>
          <p className="muted small">记录被新建或字段被修改时，自动修改字段、通知相关成员或推送到其他系统。由后台服务执行，通常在几秒内完成。</p>
          {error && <div className="form-error">{error}</div>}
          {rules?.length === 0 && <div className="empty muted">还没有自动化</div>}
          <div className="auto-list">
            {rules?.map((r) => (
              <div key={r.id} className={`auto-item ${r.enabled ? '' : 'disabled'}`}>
                <label className="switch" title={r.enabled ? '已启用' : '已停用'}>
                  <input type="checkbox" checked={r.enabled} onChange={() => toggle(r)} />
                  <span />
                </label>
                <div className="auto-item-body">
                  <div className="auto-item-name">{r.name}</div>
                  <div className="muted small">{summary(r, props)}</div>
                  <div className="muted small">
                    已运行 {r.run_count} 次{r.last_run_at ? ` · 最近 ${relativeTime(r.last_run_at)}` : ''}
                    {r.last_error && <span className="danger-text"> · 上次失败：{r.last_error}</span>}
                  </div>
                </div>
                <button className="btn small" onClick={() => setEditing({ id: r.id, body: { name: r.name, enabled: r.enabled, trigger: r.trigger, conditions: r.conditions, actions: r.actions } })}>
                  编辑
                </button>
                <button className="btn small ghost danger" onClick={() => remove(r)}>
                  删除
                </button>
              </div>
            ))}
          </div>
          <div className="form-actions">
            <button className="btn primary" onClick={() => setEditing({ id: null, body: emptyRule(props) })}>
              ＋ 新建自动化
            </button>
          </div>
        </>
      )}
    </Modal>
  )
}
