import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, setUnauthorizedHandler, tokenStore, type Me, type PublicConfig } from './api'

interface AuthState {
  user: Me | null
  config: PublicConfig | null
  loading: boolean
  /** 返回 'mfa' 表示密码正确，还需要输入动态验证码 */
  login: (email: string, password: string, otp?: string) => Promise<'ok' | 'mfa'>
  refresh: () => Promise<void>
  logout: () => Promise<void>
  setUser: (u: Me) => void
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null)
  const [config, setConfig] = useState<PublicConfig | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    setUnauthorizedHandler(() => {
      tokenStore.clear()
      setUser(null)
    })
    api.config().then(setConfig).catch(() => {})
    if (!tokenStore.get()) {
      setLoading(false)
      return
    }
    api
      .me()
      .then(setUser)
      .catch(() => tokenStore.clear())
      .finally(() => setLoading(false))
  }, [])

  const login = useCallback(async (email: string, password: string, otp?: string) => {
    const res = await api.login(email, password, otp)
    if (res.mfa_required || !res.token) return 'mfa' as const
    tokenStore.set(res.token)
    // 重新读取 /me：带上组织安全要求（必须启用双因素、密码过期）
    setUser(await api.me().catch(() => res.user))
    return 'ok' as const
  }, [])

  const refresh = useCallback(async () => {
    setUser(await api.me())
  }, [])

  const logout = useCallback(async () => {
    try {
      await api.logout()
    } finally {
      tokenStore.clear()
      setUser(null)
    }
  }, [])

  return (
    <AuthContext.Provider value={{ user, config, loading, login, refresh, logout, setUser }}>{children}</AuthContext.Provider>
  )
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth 必须在 AuthProvider 内使用')
  return ctx
}
