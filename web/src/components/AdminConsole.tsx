import { useEffect, useState, type FormEvent } from 'react'
import { api, type AdminOverview, type LicenseStatus, type OrgSettings, type ShareLink } from '../lib/api'
import { usePages } from '../lib/pages'
import { formatSize, pageTitle, relativeTime } from '../lib/util'

const fmtDate = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString('zh-CN') : '长期')

// ------------------------------------------------------------------ 概览

function Stat({ label, value, hint, tone }: { label: string; value: string | number; hint?: string; tone?: 'warn' | 'bad' }) {
  return (
    <div className={`stat ${tone ?? ''}`}>
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  )
}

export function OverviewTab() {
  const [data, setData] = useState<AdminOverview | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api.adminOverview().then(setData).catch((e) => setError(e.message))
  }, [])
  if (error) return <div className="form-error">{error}</div>
  if (!data) return <div className="muted empty">加载中…</div>
  const lic = data.license
  const seat = lic.seat_limit ? `${data.users.active} / ${lic.seat_limit}` : String(data.users.active)
  const max = Math.max(1, ...data.activity.map((a) => a.users))
  return (
    <div className="admin-overview">
      <div className="stats">
        <Stat label="启用账号" value={seat} hint={lic.seat_limit ? '已用 / 授权座席' : `共 ${data.users.total} 个账号`}
              tone={lic.seat_limit && data.users.active >= lic.seat_limit ? 'warn' : undefined} />
        <Stat label="7 天内登录" value={data.users.seen_7d} hint={`${Math.round((data.users.seen_7d / Math.max(1, data.users.active)) * 100)}% 活跃`} />
        <Stat label="已启用双因素" value={data.users.mfa_enabled} hint={`管理员 ${data.users.admins} 人`} />
        <Stat label="锁定中的账号" value={data.users.locked} tone={data.users.locked ? 'warn' : undefined} />
        <Stat label="页面" value={data.content.pages} hint={`文档 ${data.content.docs} · 数据库 ${data.content.databases}`} />
        <Stat label="7 天内编辑" value={data.content.edited_7d} hint={`新建 ${data.content.created_7d}`} />
        <Stat label="附件" value={data.files.count} hint={formatSize(data.files.bytes)} />
        <Stat label="对外分享" value={data.shares.active} hint="仍然有效的链接" />
        <Stat label="后台任务" value={data.jobs.queued + data.jobs.running} hint={`失败 ${data.jobs.failed}`} tone={data.jobs.failed ? 'bad' : undefined} />
      </div>
      <h3 className="panel-title">近 14 天活跃人数</h3>
      <div className="activity-bars" role="img" aria-label="近 14 天每日活跃人数">
        {data.activity.length === 0 && <span className="muted small">暂无数据</span>}
        {data.activity.map((a) => (
          <div key={a.day} className="activity-bar" title={`${a.day}：${a.users} 人`}>
            <span style={{ height: `${(a.users / max) * 100}%` }} />
            <em>{a.day.slice(5)}</em>
          </div>
        ))}
      </div>
      <p className="muted small">
        版本 {data.version} · 授权：{lic.licensed ? `${lic.edition_name}（${lic.customer}），${fmtDate(lic.expires_at)}到期` : lic.edition_name}
      </p>
    </div>
  )
}

// ------------------------------------------------------------------ 安全与合规

export function ComplianceTab() {
  const [s, setS] = useState<OrgSettings | null>(null)
  const [msg, setMsg] = useState('')
  const [shares, setShares] = useState<ShareLink[]>([])
  const { byId } = usePages()

  const loadShares = () => api.allShares().then(setShares).catch(() => {})
  useEffect(() => {
    api.orgSettings().then(setS)
    loadShares()
  }, [])
  if (!s) return <div className="muted empty">加载中…</div>

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setMsg('')
    try {
      setS(await api.saveOrgSettings(s))
      setMsg('已保存')
    } catch (err) {
      setMsg(err instanceof Error ? err.message : '保存失败')
    }
  }

  const revoke = async (l: ShareLink) => {
    if (!confirm('撤销这个对外分享链接？外部访问者将立即无法打开。')) return
    await api.revokeShare(l.id)
    loadShares()
  }

  return (
    <form className="form compliance" onSubmit={save}>
      <fieldset>
        <legend>登录安全</legend>
        <label>
          双因素认证
          <select value={s.mfa_required} onChange={(e) => setS({ ...s, mfa_required: e.target.value as OrgSettings['mfa_required'] })}>
            <option value="none">自愿启用</option>
            <option value="admins">管理员必须启用</option>
            <option value="all">所有本地账号必须启用</option>
          </select>
        </label>
        <p className="muted small">
          密码策略：{s.password_policy}。连续输错密码会锁定账号；登录锁定、密码有效期等阈值在部署配置（.env）中调整。
        </p>
      </fieldset>
      <fieldset>
        <legend>防泄密水印</legend>
        <label className="prop-toggle">
          <input type="checkbox" checked={s.watermark_enabled} onChange={(e) => setS({ ...s, watermark_enabled: e.target.checked })} />
          在所有页面上显示访问者水印
        </label>
        <label>
          水印内容<span className="muted small">（可用 {'{name}'} 姓名、{'{email}'} 邮箱、{'{date}'} 日期）</span>
          <input value={s.watermark_text} maxLength={100} onChange={(e) => setS({ ...s, watermark_text: e.target.value })} />
        </label>
      </fieldset>
      <fieldset>
        <legend>对外分享</legend>
        <label className="prop-toggle">
          <input type="checkbox" checked={s.share_enabled} onChange={(e) => setS({ ...s, share_enabled: e.target.checked })} />
          允许把页面通过链接分享给组织外部人员（只读）
        </label>
        <label className="prop-toggle">
          <input type="checkbox" checked={s.share_require_password} onChange={(e) => setS({ ...s, share_require_password: e.target.checked })} />
          必须设置访问密码
        </label>
        <label>
          最长有效期（天，0 表示不限制）
          <input type="number" min={0} max={3650} value={s.share_max_days} onChange={(e) => setS({ ...s, share_max_days: Number(e.target.value) || 0 })} />
        </label>
      </fieldset>
      <div className="form-actions">
        {msg && <span className="muted">{msg}</span>}
        <button className="btn primary">保存</button>
      </div>
      <h3 className="panel-title">有效的对外分享（{shares.length}）</h3>
      <div className="list">
        {shares.length === 0 && <div className="muted empty">没有对外分享的页面</div>}
        {shares.map((l) => (
          <div key={l.id} className="list-row">
            <span className="grow">
              <div>{pageTitle(byId.get(l.page_id)?.title)}</div>
              <div className="muted small">
                {l.has_password ? '有密码' : '无密码'} · {l.include_children ? '含子页面' : '仅本页'} · {fmtDate(l.expires_at)}
                {l.expires_at ? '到期' : '有效'} · 访问 {l.view_count} 次{l.last_viewed_at ? `（${relativeTime(l.last_viewed_at)}）` : ''}
              </div>
            </span>
            <button type="button" className="btn small danger" onClick={() => revoke(l)}>
              撤销
            </button>
          </div>
        ))}
      </div>
    </form>
  )
}

// ------------------------------------------------------------------ 授权

export function LicenseTab() {
  const [st, setSt] = useState<LicenseStatus | null>(null)
  const [text, setText] = useState('')
  const [msg, setMsg] = useState('')
  useEffect(() => {
    api.license().then(setSt)
  }, [])

  const upload = async (e: FormEvent) => {
    e.preventDefault()
    setMsg('')
    try {
      setSt(await api.setLicense(text))
      setText('')
      setMsg('授权已更新')
    } catch (err) {
      setMsg(err instanceof Error ? err.message : '导入失败')
    }
  }

  const readFile = async (f: File | undefined) => {
    if (f) setText((await f.text()).trim())
  }

  if (!st) return <div className="muted empty">加载中…</div>
  return (
    <div className="license">
      <div className={`license-card ${st.licensed ? 'ok' : 'none'}`}>
        <div className="license-edition">{st.edition_name}</div>
        {st.licensed ? (
          <dl>
            <dt>授权给</dt>
            <dd>{st.customer}</dd>
            <dt>座席</dt>
            <dd>
              {st.active_users} / {st.seat_limit ?? '不限'}
            </dd>
            <dt>有效期</dt>
            <dd>
              {st.expires_at ? `${fmtDate(st.expires_at)}（剩余 ${st.days_left} 天）` : '永久'}
            </dd>
            <dt>授权编号</dt>
            <dd className="mono">{st.license_id}</dd>
          </dl>
        ) : (
          <p className="muted small">
            {st.error ? `当前授权无效：${st.error}。` : '尚未导入授权。'}
            {st.enforce ? `未授权状态下最多启用 ${st.seat_limit} 个账号。` : '当前部署未开启座席限制。'}
          </p>
        )}
        {st.licensed && st.days_left !== undefined && st.days_left <= 30 && (
          <div className="form-error">授权将在 {st.days_left} 天后到期，请及时联系供应商续期。</div>
        )}
      </div>
      <form className="form" onSubmit={upload}>
        <label>
          导入授权文件（.lic）
          <input type="file" accept=".lic,.txt" onChange={(e) => readFile(e.target.files?.[0])} />
        </label>
        <label>
          或粘贴授权文本
          <textarea rows={4} className="mono" value={text} onChange={(e) => setText(e.target.value)} placeholder="WM1.…" />
        </label>
        <div className="form-actions">
          {msg && <span className="muted">{msg}</span>}
          <button className="btn primary" disabled={!text.trim()}>
            导入
          </button>
        </div>
      </form>
    </div>
  )
}
