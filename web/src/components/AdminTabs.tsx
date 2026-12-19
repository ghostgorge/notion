import { Fragment, useEffect, useState, type FormEvent } from 'react'
import { api, download, type ApiToken, type AuditEntry, type Webhook, type WebhookDelivery } from '../lib/api'
import { usePages } from '../lib/pages'
import { pageTitle, relativeTime } from '../lib/util'

const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleString('zh-CN', { hour12: false }) : '—')

// ------------------------------------------------------------------ API 令牌

export function TokensTab() {
  const [tokens, setTokens] = useState<ApiToken[]>([])
  const [form, setForm] = useState({ name: '', scope: 'read' as 'read' | 'write', expires: '90' })
  const [created, setCreated] = useState<ApiToken | null>(null)
  const [error, setError] = useState('')

  const load = () => api.tokens().then(setTokens)
  useEffect(() => {
    load()
  }, [])

  const create = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      const t = await api.createToken({ name: form.name, scope: form.scope, expires_days: form.expires ? Number(form.expires) : null })
      setCreated(t)
      setForm({ ...form, name: '' })
      load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建失败')
    }
  }

  const revoke = async (t: ApiToken) => {
    if (!confirm(`吊销令牌「${t.name}」？使用它的脚本将立即无法访问。`)) return
    await api.revokeToken(t.id)
    load()
  }

  const origin = location.origin
  return (
    <div className="admin-tab">
      <p className="muted small">
        API 令牌代表你本人调用位面接口，拥有和你相同的页面权限。请求时加上请求头 <code>Authorization: Bearer 令牌</code>。接口文档：
        <a href="/api/docs" target="_blank" rel="noreferrer">
          /api/docs
        </a>
      </p>
      {created?.token && (
        <div className="notice token-created">
          <div>令牌已创建，只显示这一次，请立即复制保存：</div>
          <code className="token-value">{created.token}</code>
          <div className="row-actions">
            <button className="btn small" onClick={() => navigator.clipboard?.writeText(created.token!)}>
              复制
            </button>
            <button className="btn small ghost" onClick={() => setCreated(null)}>
              我已保存
            </button>
          </div>
          <pre className="code-sample">{`curl -H "Authorization: Bearer ${created.token.slice(0, 10)}…" \\\n  "${origin}/api/search?q=周报"\n\ncurl -X POST -H "Authorization: Bearer …" -H "Content-Type: application/json" \\\n  -d '{"content": "## 今日进展\\n- 完成部署", "mode": "append"}' \\\n  "${origin}/api/pages/<页面ID>/content"`}</pre>
        </div>
      )}
      <form className="inline-form" onSubmit={create}>
        <input placeholder="令牌用途，例如：日报同步脚本" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required maxLength={100} />
        <select value={form.scope} onChange={(e) => setForm({ ...form, scope: e.target.value as 'read' | 'write' })}>
          <option value="read">只读</option>
          <option value="write">读写</option>
        </select>
        <select value={form.expires} onChange={(e) => setForm({ ...form, expires: e.target.value })}>
          <option value="30">30 天有效</option>
          <option value="90">90 天有效</option>
          <option value="365">1 年有效</option>
          <option value="">永不过期</option>
        </select>
        <button className="btn primary">创建令牌</button>
      </form>
      {error && <div className="form-error">{error}</div>}
      <table className="admin-table">
        <thead>
          <tr>
            <th>名称</th>
            <th>令牌</th>
            <th>权限</th>
            <th>最近使用</th>
            <th>到期</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {tokens.length === 0 && (
            <tr>
              <td colSpan={6} className="muted empty">
                还没有令牌
              </td>
            </tr>
          )}
          {tokens.map((t) => (
            <tr key={t.id}>
              <td>{t.name}</td>
              <td>
                <code>{t.prefix}…</code>
              </td>
              <td>{t.scope === 'write' ? '读写' : '只读'}</td>
              <td className="muted">{t.last_used_at ? relativeTime(t.last_used_at) : '从未'}</td>
              <td className="muted">{t.expires_at ? fmt(t.expires_at).slice(0, 10) : '永不'}</td>
              <td>
                <button className="btn small ghost danger" onClick={() => revoke(t)}>
                  吊销
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ------------------------------------------------------------------ Webhook

const EVENT_NAMES: Record<string, string> = {
  'page.created': '新建页面',
  'page.updated': '页面更新',
  'page.deleted': '删除页面',
  'row.created': '新建记录',
  'row.updated': '记录更新',
  'row.deleted': '删除记录',
  'comment.created': '新评论',
  'file.processed': '附件解析完成',
}

type HookForm = Pick<Webhook, 'name' | 'url' | 'events' | 'root_page_id' | 'enabled'>

function HookEditor({ initial, events, onSave, onCancel }: { initial: HookForm; events: string[]; onSave: (f: HookForm) => Promise<void>; onCancel: () => void }) {
  const { pages } = usePages()
  const [form, setForm] = useState(initial)
  const [error, setError] = useState('')
  const roots = pages.filter((p) => p.kind !== 'row')
  const save = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await onSave(form)
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    }
  }
  return (
    <form className="form" onSubmit={save}>
      <label>
        名称
        <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required maxLength={100} />
      </label>
      <label>
        推送地址
        <input value={form.url} placeholder="https://oa.corp.local/hooks/weimian" onChange={(e) => setForm({ ...form, url: e.target.value })} required />
      </label>
      <fieldset>
        <legend>订阅的事件</legend>
        <div className="check-grid">
          {events.map((ev) => (
            <label key={ev} className="check">
              <input
                type="checkbox"
                checked={form.events.includes(ev)}
                onChange={(e) => setForm({ ...form, events: e.target.checked ? [...form.events, ev] : form.events.filter((x) => x !== ev) })}
              />
              {EVENT_NAMES[ev] ?? ev} <code className="muted">{ev}</code>
            </label>
          ))}
        </div>
      </fieldset>
      <label>
        范围
        <select value={form.root_page_id ?? ''} onChange={(e) => setForm({ ...form, root_page_id: e.target.value || null })}>
          <option value="">全部页面</option>
          {roots.map((p) => (
            <option key={p.id} value={p.id}>
              仅「{pageTitle(p.title)}」及其子页面
            </option>
          ))}
        </select>
      </label>
      <label className="check">
        <input type="checkbox" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} />
        启用
      </label>
      {error && <div className="form-error">{error}</div>}
      <div className="form-actions">
        <button type="button" className="btn" onClick={onCancel}>
          取消
        </button>
        <button className="btn primary" disabled={!form.events.length}>
          保存
        </button>
      </div>
    </form>
  )
}

export function WebhooksTab() {
  const [hooks, setHooks] = useState<Webhook[]>([])
  const [events, setEvents] = useState<string[]>([])
  const [editing, setEditing] = useState<{ id: string | null; form: HookForm } | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [deliveries, setDeliveries] = useState<WebhookDelivery[]>([])

  const load = () => api.webhooks().then(setHooks)
  useEffect(() => {
    load()
    api.webhookEvents().then(setEvents)
  }, [])
  const loadDeliveries = (id: string) => api.deliveries(id).then(setDeliveries)
  useEffect(() => {
    if (!open) return
    loadDeliveries(open)
    const t = setInterval(() => loadDeliveries(open), 3000)
    return () => clearInterval(t)
  }, [open])

  const save = async (form: HookForm) => {
    if (editing?.id) await api.updateWebhook(editing.id, form)
    else await api.createWebhook(form)
    setEditing(null)
    load()
  }

  if (editing) return <HookEditor initial={editing.form} events={events} onSave={save} onCancel={() => setEditing(null)} />

  return (
    <div className="admin-tab">
      <p className="muted small">
        页面、数据库记录或评论发生变化时，位面会向指定地址 POST 一个 JSON。请求头 <code>X-Weimian-Signature</code> 为
        <code>sha256=HMAC(密钥, 时间戳 + "." + 请求体)</code>，时间戳见 <code>X-Weimian-Timestamp</code>。失败会自动重试 5 次。
      </p>
      <div className="form-actions" style={{ justifyContent: 'flex-start' }}>
        <button className="btn primary" onClick={() => setEditing({ id: null, form: { name: '', url: '', events: ['page.created', 'comment.created'], root_page_id: null, enabled: true } })}>
          ＋ 新建 Webhook
        </button>
      </div>
      {hooks.length === 0 && <div className="empty muted">还没有 Webhook</div>}
      {hooks.map((h) => (
        <div key={h.id} className={`hook ${h.enabled ? '' : 'disabled'}`}>
          <div className="hook-head">
            <div>
              <div className="hook-name">
                {h.name} {!h.enabled && <span className="tag">已停用</span>}
              </div>
              <div className="muted small">{h.url}</div>
              <div className="muted small">{h.events.map((e) => EVENT_NAMES[e] ?? e).join('、')}</div>
            </div>
            <div className="row-actions">
              <button className="btn small" onClick={() => api.testWebhook(h.id).then(() => setOpen(h.id))}>
                发送测试
              </button>
              <button className="btn small" onClick={() => setOpen(open === h.id ? null : h.id)}>
                推送记录
              </button>
              <button className="btn small" onClick={() => setEditing({ id: h.id, form: { name: h.name, url: h.url, events: h.events, root_page_id: h.root_page_id, enabled: h.enabled } })}>
                编辑
              </button>
              <button
                className="btn small ghost danger"
                onClick={async () => {
                  if (confirm(`删除 Webhook「${h.name}」？`)) {
                    await api.deleteWebhook(h.id)
                    load()
                  }
                }}
              >
                删除
              </button>
            </div>
          </div>
          <div className="hook-secret">
            <span className="muted small">签名密钥</span>
            <code>{h.secret}</code>
            <button className="btn small ghost" onClick={() => navigator.clipboard?.writeText(h.secret)}>
              复制
            </button>
            <button
              className="btn small ghost"
              onClick={async () => {
                if (confirm('重新生成密钥后，接收方需要同步更新。继续？')) {
                  await api.rotateWebhookSecret(h.id)
                  load()
                }
              }}
            >
              重新生成
            </button>
          </div>
          {open === h.id && (
            <table className="admin-table deliveries">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>事件</th>
                  <th>状态</th>
                  <th>响应</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {deliveries.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted empty">
                      暂无推送
                    </td>
                  </tr>
                )}
                {deliveries.map((d) => (
                  <tr key={d.id}>
                    <td className="muted">{fmt(d.created_at)}</td>
                    <td>
                      <code>{d.event}</code>
                    </td>
                    <td>
                      <span className={`tag delivery-${d.status}`}>{d.status === 'success' ? '成功' : d.status === 'failed' ? '失败' : '等待中'}</span>
                      {d.attempts > 1 && <span className="muted small"> 第 {d.attempts} 次</span>}
                    </td>
                    <td className="muted small" title={d.response_body ?? ''}>
                      {d.response_status ?? ''} {(d.response_body ?? '').slice(0, 40)}
                    </td>
                    <td>
                      {d.status === 'failed' && (
                        <button className="btn small ghost" onClick={() => api.redeliver(d.id).then(() => loadDeliveries(h.id))}>
                          重新推送
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ 审计日志

const ACTION_NAMES: Record<string, string> = {
  login: '登录',
  'login.failed': '登录失败',
  'password.change': '修改密码',
  'user.create': '创建成员',
  'user.update': '修改成员',
  'group.create': '创建团队',
  'group.update': '修改团队',
  'group.delete': '删除团队',
  'page.share': '修改共享',
  'page.export': '导出页面',
  'page.delete_permanently': '彻底删除页面',
  'database.export': '导出数据库',
  'file.download': '下载附件',
  'token.create': '创建 API 令牌',
  'token.revoke': '吊销 API 令牌',
  'webhook.create': '创建 Webhook',
  'webhook.update': '修改 Webhook',
  'webhook.delete': '删除 Webhook',
  'webhook.rotate_secret': '重置 Webhook 密钥',
  'audit.export': '导出审计日志',
}

const PAGE_SIZE = 50

export function AuditTab() {
  const [items, setItems] = useState<AuditEntry[]>([])
  const [total, setTotal] = useState(0)
  const [actions, setActions] = useState<string[]>([])
  const [filter, setFilter] = useState({ action: '', q: '', since: '', until: '' })
  const [offset, setOffset] = useState(0)
  const [open, setOpen] = useState<string | null>(null)

  const params = () => ({
    action: filter.action || undefined,
    q: filter.q || undefined,
    since: filter.since ? new Date(filter.since).toISOString() : undefined,
    until: filter.until ? new Date(new Date(filter.until).getTime() + 86400000).toISOString() : undefined,
  })
  useEffect(() => {
    api.auditActions().then(setActions)
  }, [])
  useEffect(() => {
    const t = setTimeout(() => {
      api.auditLogs({ ...params(), offset, limit: PAGE_SIZE }).then((r) => {
        setItems(r.items)
        setTotal(r.total)
      })
    }, 200)
    return () => clearTimeout(t)
  }, [filter, offset])

  const exportCsv = () => {
    const q = new URLSearchParams()
    for (const [k, v] of Object.entries(params())) if (v) q.set(k, v)
    download(`/api/audit-logs/export?${q}`)
  }

  const set = (patch: Partial<typeof filter>) => {
    setOffset(0)
    setFilter({ ...filter, ...patch })
  }

  return (
    <div className="admin-tab">
      <div className="inline-form">
        <select value={filter.action} onChange={(e) => set({ action: e.target.value })}>
          <option value="">全部操作</option>
          {actions.map((a) => (
            <option key={a} value={a}>
              {ACTION_NAMES[a] ?? a}
            </option>
          ))}
        </select>
        <input placeholder="搜索用户、对象、IP" value={filter.q} onChange={(e) => set({ q: e.target.value })} />
        <input type="date" value={filter.since} onChange={(e) => set({ since: e.target.value })} title="开始日期" />
        <input type="date" value={filter.until} onChange={(e) => set({ until: e.target.value })} title="结束日期" />
        <button className="btn" onClick={exportCsv}>
          导出 CSV
        </button>
      </div>
      <table className="admin-table audit">
        <thead>
          <tr>
            <th>时间</th>
            <th>用户</th>
            <th>操作</th>
            <th>对象</th>
            <th>IP</th>
          </tr>
        </thead>
        <tbody>
          {items.length === 0 && (
            <tr>
              <td colSpan={5} className="muted empty">
                没有记录
              </td>
            </tr>
          )}
          {items.map((i) => (
            <Fragment key={i.id}>
              <tr className="clickable" onClick={() => setOpen(open === i.id ? null : i.id)}>
                <td className="muted nowrap">{fmt(i.at)}</td>
                <td>{i.user_email || '—'}</td>
                <td>
                  <span className={`tag ${i.action === 'login.failed' ? 'delivery-failed' : ''}`}>{ACTION_NAMES[i.action] ?? i.action}</span>
                </td>
                <td>{i.target_title || (i.target_id ? <code>{i.target_id.slice(0, 8)}</code> : '')}</td>
                <td className="muted">{i.ip}</td>
              </tr>
              {open === i.id && (
                <tr className="audit-detail">
                  <td colSpan={5}>
                    <div className="muted small">客户端：{i.user_agent || '—'}</div>
                    {Object.keys(i.detail).length > 0 && <pre>{JSON.stringify(i.detail, null, 2)}</pre>}
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
      <div className="pager">
        <span className="muted small">共 {total} 条</span>
        <button className="btn small" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
          上一页
        </button>
        <button className="btn small" disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>
          下一页
        </button>
      </div>
    </div>
  )
}
