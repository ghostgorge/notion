import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { tokenStore } from './lib/api'
import 'katex/dist/katex.min.css'
import './styles.css'

// 单点登录回调：/sso#token=...&next=/p/xxx（在路由初始化之前处理）
if (location.pathname === '/sso') {
  const params = new URLSearchParams(location.hash.slice(1))
  const token = params.get('token')
  const next = params.get('next') || '/'
  if (token) tokenStore.set(token)
  history.replaceState(null, '', next.startsWith('/') && !next.startsWith('//') ? next : '/')
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
