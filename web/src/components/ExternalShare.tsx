import { useEffect, useState } from 'react'
import { api, type OrgConfig, type ShareLink } from '../lib/api'
import { relativeTime, copyText } from '../lib/util'

const fmtDate = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString('zh-CN') : '长期有效')

/** 共享对话框中的「对外分享」：生成只读链接给组织外部人员。需要完全控制权限。 */
export default function ExternalShare({ pageId, canManage }: { pageId: string; canManage: boolean }) {
  const [org, setOrg] = useState<OrgConfig | null>(null)
  const [links, setLinks] = useState<ShareLink[]>([])
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ days: '7', password: '', children: false, download: true })
  const [copied, setCopied] = useState('')
  const [error, setError] = useState('')

  const load = () => api.shares(pageId).then(setLinks).catch(() => {})
  useEffect(() => {
    api.org().then((o) => {
      setOrg(o)
      if (o.share_max_days) setForm((f) => ({ ...f, days: String(Math.min(7, o.share_max_days)) }))
    })
    if (canManage) load()
  }, [pageId, canManage])

  if (!org) return null
  if (!org.share_enabled) {
    return <p className="muted small external-share">管理员已关闭对外分享。</p>
  }
  if (!canManage) {
    return <p className="muted small external-share">需要「完全控制」权限才能对外分享此页面。</p>
  }

  const create = async () => {
    setError('')
    try {
      const link = await api.createShare(pageId, {
        expires_days: Number(form.days) || null,
        password: form.password || undefined,
        include_children: form.children,
        allow_download: form.download,
      })
      setOpen(false)
      setForm({ ...form, password: '' })
      await load()
      copy(link)
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建失败')
    }
  }

  const copy = (l: ShareLink) => {
    copyText(`${location.origin}${l.url}`)
    setCopied(l.id)
    setTimeout(() => setCopied(''), 1500)
  }

  const revoke = async (l: ShareLink) => {
    if (!confirm('撤销这个链接？已经拿到链接的人将无法再访问。')) return
    await api.revokeShare(l.id)
    load()
  }

  const active = links.filter((l) => l.active)
  return (
    <div className="external-share">
      <div className="external-head">
        <strong>对外分享</strong>
        <span className="muted small">组织外部的人无需账号即可只读查看，访问会记入审计日志</span>
        {!open && (
          <button className="btn small" onClick={() => setOpen(true)}>
            创建链接
          </button>
        )}
      </div>
      {open && (
        <div className="external-form">
          <label>
            有效期
            <select value={form.days} onChange={(e) => setForm({ ...form, days: e.target.value })}>
              {[1, 7, 30, 90, 365].filter((d) => !org.share_max_days || d <= org.share_max_days).map((d) => (
                <option key={d} value={d}>
                  {d} 天
                </option>
              ))}
              {!org.share_max_days && <option value="0">长期有效</option>}
            </select>
          </label>
          <label>
            访问密码{org.share_require_password ? '（必填）' : '（可选）'}
            <input value={form.password} maxLength={64} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="外部访问者需输入" />
          </label>
          <label className="prop-toggle">
            <input type="checkbox" checked={form.children} onChange={(e) => setForm({ ...form, children: e.target.checked })} />
            包含子页面
          </label>
          <label className="prop-toggle">
            <input type="checkbox" checked={form.download} onChange={(e) => setForm({ ...form, download: e.target.checked })} />
            允许下载附件
          </label>
          <div className="form-actions">
            <button className="btn small" onClick={() => setOpen(false)}>
              取消
            </button>
            <button className="btn small primary" onClick={create} disabled={org.share_require_password && !form.password}>
              创建并复制链接
            </button>
          </div>
        </div>
      )}
      {error && <div className="form-error">{error}</div>}
      {active.map((l) => (
        <div key={l.id} className="list-row share-link-row">
          <span className="grow">
            <code className="share-url">{`${location.origin}${l.url}`}</code>
            <div className="muted small">
              {fmtDate(l.expires_at)}
              {l.expires_at ? ' 到期' : ''} · {l.has_password ? '有密码' : '无密码'} · {l.include_children ? '含子页面' : '仅本页'} · 访问 {l.view_count} 次
              {l.last_viewed_at ? `，最近 ${relativeTime(l.last_viewed_at)}` : ''}
            </div>
          </span>
          <button className="btn small" onClick={() => copy(l)}>
            {copied === l.id ? '已复制' : '复制'}
          </button>
          <button className="btn small danger" onClick={() => revoke(l)}>
            撤销
          </button>
        </div>
      ))}
    </div>
  )
}
