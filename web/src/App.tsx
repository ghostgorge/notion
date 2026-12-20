import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './lib/auth'
import { PagesProvider } from './lib/pages'
import LoginPage from './components/LoginPage'
import Layout from './components/Layout'
import Home from './components/Home'
import PageView from './components/PageView'
import GraphPage from './components/GraphView'
import TagsView from './components/TagsView'
import SharePage from './components/SharePage'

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
          <Route path="graph" element={<GraphPage />} />
          <Route path="tags/*" element={<TagsView />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </PagesProvider>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        {/* 对外分享页面不需要登录 */}
        <Route path="s/:token" element={<SharePage />} />
        <Route
          path="*"
          element={
            <AuthProvider>
              <Gate />
            </AuthProvider>
          }
        />
      </Routes>
    </BrowserRouter>
  )
}
