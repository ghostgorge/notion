import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import DOMPurify from 'dompurify'
import katex from 'katex'
import { api, ApiError, type OrgConfig, type PublicShare } from '../lib/api'
import { formatSize, pageTitle } from '../lib/util'
import Logo from './Logo'
import { fillWatermark, Watermark } from './Security'

/** 对外分享的只读页面：/s/:token，不需要登录。 */
export default function SharePage() {
  const { token = '' } = useParams()
  const [params] = useSearchParams()
  const page = params.get('page')
  const [data, setData] = useState<PublicShare | null>(null)
  const [error, setError] = useState('')
  const [password, setPassword] = useState('')
  const [pwError, setPwError] = useState('')
  const [org, setOrg] = useState<OrgConfig | null>(null)
  const body = useRef<HTMLDivElement>(null)

  const load = () => {
    setError('')
    api
      .publicShare(token, page)
      .then(setData)
      .catch((e) => setError(e instanceof ApiError && e.status === 404 ? '链接不存在、已过期或已被撤销。' : e.message))
  }
  useEffect(load, [token, page])
  useEffect(() => {
    api.org().then(setOrg).catch(() => {})
  }, [])

  useEffect(() => {
    if (data?.title) document.title = `${data.title} · ${data.app_name}`
    window.scrollTo(0, 0)
  }, [data])

  const html = useMemo(() => (data?.html ? DOMPurify.sanitize(data.html, { ADD_ATTR: ['data-latex', 'data-type'] }) : ''), [data])

  // 公式：服务端输出 LaTeX 源码，这里用 KaTeX 渲染
  useEffect(() => {
    body.current?.querySelectorAll<HTMLElement>('[data-latex]').forEach((el) => {
      try {
        katex.render(el.dataset.latex ?? '', el, { displayMode: el.dataset.type === 'mathBlock', throwOnError: false, strict: 'ignore' })
      } catch {
        /* 保留源码 */
      }
    })
  }, [html])

  const unlock = async (e: FormEvent) => {
    e.preventDefault()
    setPwError('')
    try {
      await api.unlockShare(token, password)
      load()
    } catch (err) {
      setPwError(err instanceof Error ? err.message : '密码错误')
    }
  }

  const link = (id: string) => (data?.root_id === id ? `/s/${token}` : `/s/${token}?page=${id}`)

  return (
    <div className="share-page">
      <header className="share-top">
        <Logo size={22} />
        <span>{data?.app_name ?? '位面'}</span>
        <span className="muted small">外部分享 · 只读</span>
        {data?.expires_at && <span className="muted small grow-right">链接 {new Date(data.expires_at).toLocaleDateString('zh-CN')} 到期</span>}
      </header>
      {error && <div className="share-empty">{error}</div>}
      {!error && !data && <div className="share-empty muted">加载中…</div>}
      {data?.locked && (
        <form className="login-card share-lock" onSubmit={unlock}>
          <h2>此页面需要访问密码</h2>
          <label>
            访问密码
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus required />
          </label>
          {pwError && <div className="form-error">{pwError}</div>}
          <button className="btn primary block">查看</button>
        </form>
      )}
      {data && !data.locked && (
        <article className="share-article">
          {!!data.breadcrumb?.length && (
            <nav className="share-crumbs">
              {data.breadcrumb.map((c) => (
                <Link key={c.id} to={link(c.id)}>
                  {pageTitle(c.title)}
                </Link>
              ))}
            </nav>
          )}
          <h1>
            {data.icon && <span className="share-icon">{data.icon}</span>}
            {data.title}
          </h1>
          {data.updated_at && <p className="muted small">更新于 {new Date(data.updated_at).toLocaleString('zh-CN', { hour12: false })}</p>}
          {/* 内容由服务端从文档结构生成并转义，这里再做一次净化 */}
          <div ref={body} className="prose" dangerouslySetInnerHTML={{ __html: html }} />
          {!!data.attachments?.length && (
            <section className="share-section">
              <h3>附件</h3>
              {data.attachments.map((f) => (
                <a key={f.id} className="share-file" href={f.url}>
                  📎 {f.name} <span className="muted small">{formatSize(f.size)}</span>
                </a>
              ))}
            </section>
          )}
          {!!data.children?.length && (
            <section className="share-section">
              <h3>子页面</h3>
              {data.children.map((c) => (
                <Link key={c.id} className="share-child" to={link(c.id)}>
                  {c.icon ?? '📄'} {pageTitle(c.title)}
                </Link>
              ))}
            </section>
          )}
        </article>
      )}
      {org?.watermark_enabled && data && !data.locked && <Watermark text={fillWatermark('外部分享 {date}', {})} />}
    </div>
  )
}
