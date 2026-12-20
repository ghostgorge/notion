import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { copyText } from '../lib/util'
import { api, tokenStore, type OrgConfig } from '../lib/api'
import { useAuth } from '../lib/auth'

// ------------------------------------------------------------------ 双因素认证

/** 启用 / 关闭双因素认证。用于「我的账号」和首次登录时的强制设置。 */
export function MfaSection({ onDone, compact = false }: { onDone?: () => void; compact?: boolean }) {
  const { user, refresh } = useAuth()
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(null)
  const [code, setCode] = useState('')
  const [codes, setCodes] = useState<string[] | null>(null)
  const [disable, setDisable] = useState({ open: false, password: '', code: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  if (user?.auth_source && user.auth_source !== 'local') {
    return <p className="muted small">企业账号的双因素认证由统一身份系统负责。</p>
  }

  const start = async () => {
    setError('')
    try {
      setSetup(await api.mfaSetup())
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败')
    }
  }

  const enable = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const res = await api.mfaEnable(code.trim())
      setCodes(res.recovery_codes)
      setSetup(null)
      setCode('')
    } catch (err) {
      setError(err instanceof Error ? err.message : '验证失败')
    } finally {
      setBusy(false)
    }
  }

  const finish = async () => {
    setCodes(null)
    await refresh()
    onDone?.()
  }

  const turnOff = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await api.mfaDisable(disable.password, disable.code.trim())
      setDisable({ open: false, password: '', code: '' })
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败')
    }
  }

  if (codes) {
    return (
      <div className="mfa-box">
        <p>
          <strong>双因素认证已启用。</strong>请把下面的恢复码保存在安全的地方（例如打印或存入密码管理器）。
          手机丢失时，每个恢复码可代替验证码登录一次。<strong>恢复码只显示这一次。</strong>
        </p>
        <div className="recovery-codes" data-testid="recovery-codes">
          {codes.map((c) => (
            <code key={c}>{c}</code>
          ))}
        </div>
        <div className="form-actions">
          <button type="button" className="btn" onClick={() => copyText(codes.join('\n'))}>
            复制
          </button>
          <button type="button" className="btn primary" onClick={finish}>
            我已保存
          </button>
        </div>
      </div>
    )
  }

  if (setup) {
    return (
      <form className="mfa-box" onSubmit={enable}>
        <div className="mfa-setup">
          <img src={setup.qr} alt="双因素认证二维码" width={168} height={168} />
          <div>
            <ol className="small">
              <li>在手机上打开验证器 App（企业微信、钉钉、飞书的“动态口令”，或 Microsoft / Google Authenticator 等）。</li>
              <li>扫描左侧二维码；无法扫码时手动输入密钥：</li>
            </ol>
            <code className="mfa-secret">{setup.secret.replace(/(.{4})/g, '$1 ').trim()}</code>
            <label>
              输入 App 显示的 6 位验证码
              <input
                className="otp-input"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
                autoFocus
                required
              />
            </label>
          </div>
        </div>
        {error && <div className="form-error">{error}</div>}
        <div className="form-actions">
          <button type="button" className="btn" onClick={() => setSetup(null)}>
            取消
          </button>
          <button className="btn primary" disabled={busy || code.length !== 6}>
            启用
          </button>
        </div>
      </form>
    )
  }

  if (user?.mfa_enabled) {
    return (
      <div className="mfa-box">
        <p>
          <span className="pill ok">已启用</span> 登录时除密码外，还需要输入手机验证器上的动态验证码。
        </p>
        {!compact &&
          (disable.open ? (
            <form className="form inline-form" onSubmit={turnOff}>
              <input type="password" placeholder="当前密码" value={disable.password} onChange={(e) => setDisable({ ...disable, password: e.target.value })} required />
              <input placeholder="验证码或恢复码" value={disable.code} onChange={(e) => setDisable({ ...disable, code: e.target.value })} required />
              <button className="btn small danger">关闭双因素认证</button>
              <button type="button" className="btn small" onClick={() => setDisable({ open: false, password: '', code: '' })}>
                取消
              </button>
            </form>
          ) : (
            <button type="button" className="btn small" onClick={() => setDisable({ ...disable, open: true })}>
              关闭…
            </button>
          ))}
        {error && <div className="form-error">{error}</div>}
      </div>
    )
  }

  return (
    <div className="mfa-box">
      <p className="muted small">启用后，即使密码泄露，他人没有你的手机也无法登录。</p>
      <button type="button" className="btn primary small" onClick={start}>
        启用双因素认证
      </button>
      {error && <div className="form-error">{error}</div>}
    </div>
  )
}

// ------------------------------------------------------------------ 修改密码

export function PasswordForm({ onDone, required = false }: { onDone?: () => void; required?: boolean }) {
  const { config, setUser } = useAuth()
  const [oldPw, setOldPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [confirmPw, setConfirmPw] = useState('')
  const [msg, setMsg] = useState('')

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (newPw !== confirmPw) {
      setMsg('两次输入的新密码不一致')
      return
    }
    setMsg('')
    try {
      const updated = await api.updateMe({ old_password: oldPw, new_password: newPw })
      // 修改密码后其他设备自动下线，本设备换发新令牌
      if (updated.token) tokenStore.set(updated.token)
      setUser(updated)
      setOldPw('')
      setNewPw('')
      setConfirmPw('')
      setMsg('密码已修改，其他设备上的登录已失效')
      onDone?.()
    } catch (err) {
      setMsg(err instanceof Error ? err.message : '保存失败')
    }
  }

  return (
    <form className="form" onSubmit={save}>
      <label>
        原密码
        <input type="password" value={oldPw} onChange={(e) => setOldPw(e.target.value)} required autoComplete="current-password" />
      </label>
      <label>
        新密码<span className="muted small">（{config?.password_policy ?? '至少 8 位'}）</span>
        <input type="password" value={newPw} onChange={(e) => setNewPw(e.target.value)} required autoComplete="new-password" />
      </label>
      <label>
        确认新密码
        <input type="password" value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} required autoComplete="new-password" />
      </label>
      <div className="form-actions">
        {msg && <span className="muted">{msg}</span>}
        <button className="btn primary">{required ? '修改并继续' : '修改密码'}</button>
      </div>
    </form>
  )
}

/** 退出所有设备 */
export function SessionsSection() {
  const { logout } = useAuth()
  const run = async () => {
    if (!confirm('退出所有设备（包括当前设备）上的登录？需要重新登录。')) return
    await api.logoutAll()
    await logout()
  }
  return (
    <div className="mfa-box">
      <p className="muted small">怀疑账号在其他电脑上未退出、或被他人使用时，可以让所有设备立即下线。</p>
      <button type="button" className="btn small danger" onClick={run}>
        退出所有设备
      </button>
    </div>
  )
}

// ------------------------------------------------------------------ 登录后的强制安全要求

/** 组织要求启用双因素、或密码已过期时，在进入系统前完成设置。 */
export function SecurityGate() {
  const { user, logout, refresh } = useAuth()
  if (!user) return null
  const mfa = !!user.mfa_setup_required
  const expired = !!user.password_expired && !mfa
  if (!mfa && !expired) return null
  return (
    <div className="modal-backdrop security-gate">
      <div className="modal" style={{ width: 620 }}>
        <div className="modal-head">
          <h2>{mfa ? '请启用双因素认证' : '密码已过期'}</h2>
        </div>
        <p className="muted">
          {mfa
            ? '根据组织的安全要求，你的账号需要启用双因素认证后才能继续使用。'
            : '根据组织的安全要求，你的密码已到期，请设置一个新密码。'}
        </p>
        {mfa ? <MfaSection compact onDone={refresh} /> : <PasswordForm required onDone={refresh} />}
        <div className="form-actions">
          <button type="button" className="btn" onClick={logout}>
            退出登录
          </button>
        </div>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ 防泄密水印

function svgTile(text: string, dark: boolean): string {
  const esc = text.replace(/[<>&"]/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' })[c]!)
  const fill = dark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)'
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="340" height="220">` +
    `<text x="20" y="130" transform="rotate(-22 170 110)" font-size="15" font-family="sans-serif" fill="${fill}">${esc}</text></svg>`
  return `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}")`
}

export function fillWatermark(template: string, vars: { name?: string; email?: string }): string {
  const date = new Date().toLocaleDateString('zh-CN')
  return template
    .replace(/\{name\}/g, vars.name ?? '')
    .replace(/\{email\}/g, vars.email ?? '')
    .replace(/\{date\}/g, date)
    .trim()
}

/** 平铺在页面最上层、不拦截鼠标的水印。 */
export function Watermark({ text }: { text: string }) {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === 'dark')
  useEffect(() => {
    const obs = new MutationObserver(() => setDark(document.documentElement.dataset.theme === 'dark'))
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => obs.disconnect()
  }, [])
  const bg = useMemo(() => svgTile(text, dark), [text, dark])
  if (!text) return null
  return <div className="watermark" aria-hidden="true" data-testid="watermark" style={{ backgroundImage: bg }} />
}

/** 登录后的水印：读取组织设置，按当前用户填充。 */
export function OrgWatermark() {
  const { user } = useAuth()
  const [org, setOrg] = useState<OrgConfig | null>(null)
  useEffect(() => {
    api.org().then(setOrg).catch(() => {})
    const t = setInterval(() => api.org().then(setOrg).catch(() => {}), 5 * 60_000)
    return () => clearInterval(t)
  }, [])
  if (!org?.watermark_enabled || !user) return null
  return <Watermark text={fillWatermark(org.watermark_text || '{name} {email} {date}', user)} />
}
