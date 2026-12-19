import { useState, type FormEvent } from 'react'
import { useAuth } from '../lib/auth'
import Logo from './Logo'

export default function LoginPage() {
  const { login, config } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await login(email, password)
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败')
    } finally {
      setBusy(false)
    }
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
        <label>
          邮箱
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus required />
        </label>
        <label>
          密码
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>
        {error && <div className="form-error">{error}</div>}
        <button className="btn primary block" disabled={busy}>
          {busy ? '登录中…' : '登录'}
        </button>
        <p className="login-hint">账号由管理员统一开通。忘记密码请联系管理员重置。</p>
      </form>
    </div>
  )
}
