import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type PageRef } from '../lib/api'
import { pageTitle } from '../lib/util'

function Highlight({ text, word }: { text: string; word: string }) {
  if (!word) return <>{text}</>
  const idx = text.toLowerCase().indexOf(word.toLowerCase())
  if (idx < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, idx)}
      <mark>{text.slice(idx, idx + word.length)}</mark>
      {text.slice(idx + word.length)}
    </>
  )
}

/** 页面底部的「反向链接」：哪些页面链接到了本页，以及哪些页面提到了本页标题但还没有链接 */
export default function BacklinksPanel({ pageId, title }: { pageId: string; title: string }) {
  const [data, setData] = useState<{ links: PageRef[]; mentions: PageRef[] } | null>(null)
  const [open, setOpen] = useState(() => localStorage.getItem('weimian.backlinks') !== '0')
  const [showMentions, setShowMentions] = useState(false)

  useEffect(() => {
    let alive = true
    const load = () =>
      api
        .backlinks(pageId)
        .then((d) => alive && setData(d))
        .catch(() => {})
    setData(null)
    load()
    window.addEventListener('focus', load)
    return () => {
      alive = false
      window.removeEventListener('focus', load)
    }
  }, [pageId])

  if (!data) return null
  const toggle = () => {
    localStorage.setItem('weimian.backlinks', open ? '0' : '1')
    setOpen(!open)
  }

  return (
    <section className="backlinks">
      <button className="backlinks-head" onClick={toggle}>
        <span className="caret">{open ? '▾' : '▸'}</span>
        反向链接 <span className="muted">{data.links.length}</span>
        {data.mentions.length > 0 && <span className="muted small">· 未链接的提及 {data.mentions.length}</span>}
      </button>
      {open && (
        <>
          {data.links.length === 0 && <div className="muted small backlinks-empty">还没有页面链接到这里。在其他页面输入「[[{pageTitle(title)}」即可引用本页。</div>}
          {data.links.map((r) => (
            <Link key={r.id} to={`/p/${r.id}`} className="ref-card" data-preview-id={r.id}>
              <span className="ref-title">
                {r.icon || '📄'} {pageTitle(r.title)}
              </span>
              {r.snippet && (
                <span className="muted small ref-snippet">
                  <Highlight text={r.snippet} word={title} />
                </span>
              )}
            </Link>
          ))}
          {data.mentions.length > 0 && (
            <>
              <button className="backlinks-sub" onClick={() => setShowMentions((v) => !v)}>
                <span className="caret">{showMentions ? '▾' : '▸'}</span>
                未链接的提及 <span className="muted">{data.mentions.length}</span>
                <span className="muted small">（正文出现了本页标题，可改为 [[链接]]）</span>
              </button>
              {showMentions &&
                data.mentions.map((r) => (
                  <Link key={r.id} to={`/p/${r.id}`} className="ref-card mention" data-preview-id={r.id}>
                    <span className="ref-title">
                      {r.icon || '📄'} {pageTitle(r.title)}
                    </span>
                    {r.snippet && (
                      <span className="muted small ref-snippet">
                        <Highlight text={r.snippet} word={title} />
                      </span>
                    )}
                  </Link>
                ))}
            </>
          )}
        </>
      )}
    </section>
  )
}
