import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './lib/auth'
import { PagesProvider } from './lib/pages'
import LoginPage from './components/LoginPage'
import Layout from './components/Layout'
import Home from './components/Home'
import PageView from './components/PageView'

function Gate() {
  const { user, loading } = useAuth()
  if (loading) return <div className="splash">加载中…</div>
  if (!user) return <LoginPage />
  return (
    <PagesProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Home />} />
          <Route path="p/:pageId" element={<PageView />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </PagesProvider>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Gate />
      </AuthProvider>
    </BrowserRouter>
  )
}
