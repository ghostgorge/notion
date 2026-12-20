import { useState, type FormEvent } from 'react'
import { useAuth } from '../lib/auth'
import Logo from './Logo'

export default function LoginPage() {
  const { login, config } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(() => new URLSearchParams(location.search).get('sso_error') ?? '')
  const [busy, setBusy] = useState(false)
  const [otpStep, setOtpStep] = useState(false)
  const [otp, setOtp] = useState('')
  const ldap = !!config?.ldap_enabled

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await login(email, password, otpStep ? otp : undefined)
      if (result === 'mfa') {
        setOtpStep(true)
        return
      }
      if (location.pathname === '/login') history.replaceState(null, '', '/')
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败')
    } finally {
      setBusy(false)
    }
  }

  const sso = () => {
    const next = location.pathname.startsWith('/p/') ? location.pathname : '/'
    location.href = `/api/auth/oidc/login?next=${encodeURIComponent(next)}`
  }

  return (
    <div className="login">
      <form className="login-card" onSubmit={submit}>
        <div className="login-brand">
          <Logo size={44} />
          <div>
            <h1>{config?.app_name ?? '位面'}</h1>
            <p>企业知识协作平台</p>
          </div>
        </div>
        {config?.oidc_enabled && (
          <>
            <button type="button" className="btn block sso-btn" onClick={sso}>
              {config.oidc_button_text || '企业统一登录'}
            </button>
            <div className="login-divider">
              <span>或使用账号密码</span>
            </div>
          </>
        )}
        {otpStep ? (
          <>
            <p className="login-step">
              账号 <strong>{email}</strong> 已启用双因素认证，请输入手机验证器 App 上的 6 位验证码。
            </p>
            <label>
              验证码
              <input
                className="otp-input"
                value={otp}
                onChange={(e) => setOtp(e.target.value.trim())}
                autoFocus
                required
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={20}
                placeholder="123456"
              />
            </label>
            <p className="muted small">手机丢失时可输入一个恢复码（形如 abcd-efgh-ijkl），或联系管理员重置。</p>
          </>
        ) : (
          <>
        <label>
          {ldap ? '域账号或邮箱' : '邮箱'}
          <input
            type={ldap ? 'text' : 'email'}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoFocus
            required
            autoComplete="username"
          />
        </label>
        <label>
          密码
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
        </label>
          </>
        )}
        {error && <div className="form-error">{error}</div>}
        <button className="btn primary block" disabled={busy}>
          {busy ? '登录中…' : otpStep ? '验证' : '登录'}
        </button>
        {otpStep && (
          <button type="button" className="btn block link-btn" onClick={() => { setOtpStep(false); setOtp(''); setError('') }}>
            返回
          </button>
        )}
        <p className="login-hint">
          {ldap ? '使用企业域账号（与电脑开机密码相同）登录。' : '账号由管理员统一开通。忘记密码请联系管理员重置。'}
        </p>
      </form>
    </div>
  )
}
