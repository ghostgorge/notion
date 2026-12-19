import { useNavigate } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { usePages } from '../lib/pages'
import { pageTitle, relativeTime } from '../lib/util'
import { pageIcon } from './Sidebar'
import { useUI } from './Layout'

export default function Home() {
  const { user } = useAuth()
  const { pages, createPage } = usePages()
  const navigate = useNavigate()
  const { open } = useUI()
  const recent = [...pages].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 8)

  const hour = new Date().getHours()
  const greet = hour < 6 ? '夜深了' : hour < 12 ? '早上好' : hour < 18 ? '下午好' : '晚上好'

  return (
    <div className="home">
      <h1>
        {greet}，{user?.name}
      </h1>
      <button
        className="btn primary"
        onClick={async () => {
          const p = await createPage(null)
          navigate(`/p/${p.id}`)
        }}
      >
        ＋ 新建页面
      </button>{' '}
      <button
        className="btn"
        onClick={async () => {
          const p = await createPage(null, { kind: 'database' })
          navigate(`/p/${p.id}`)
        }}
      >
        🗃 新建数据库
      </button>{' '}
      <button className="btn" onClick={() => open('templates')}>
        🧩 从模板新建
      </button>{' '}
      <button className="btn" onClick={() => open('import')}>
        ⇪ 导入
      </button>
      <h3>最近更新</h3>
      {recent.length === 0 ? (
        <p className="muted">还没有任何页面，先新建一个吧。</p>
      ) : (
        <div className="recent-grid">
          {recent.map((p) => (
            <button key={p.id} className="recent-card" onClick={() => navigate(`/p/${p.id}`)}>
              <span className="recent-icon">{pageIcon(p)}</span>
              <span className="recent-title">{pageTitle(p.title)}</span>
              <span className="muted small">{relativeTime(p.updated_at)}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
