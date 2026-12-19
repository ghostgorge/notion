import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type SearchHit } from '../lib/api'
import { pageTitle, relativeTime } from '../lib/util'
import Modal from './Modal'

function Highlight({ text, q }: { text: string; q: string }) {
  if (!q) return <>{text}</>
  const idx = text.toLowerCase().indexOf(q.toLowerCase())
  if (idx < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, idx)}
      <mark>{text.slice(idx, idx + q.length)}</mark>
      {text.slice(idx + q.length)}
    </>
  )
}

export default function SearchDialog({ onClose }: { onClose: () => void }) {
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<SearchHit[]>([])
  const [active, setActive] = useState(0)
  const navigate = useNavigate()

  useEffect(() => {
    const query = q.trim()
    if (!query) {
      setHits([])
      return
    }
    const t = setTimeout(() => {
      api.search(query).then((r) => {
        setHits(r)
        setActive(0)
      })
    }, 200)
    return () => clearTimeout(t)
  }, [q])

  const go = (hit: SearchHit) => {
    navigate(`/p/${hit.id}`)
    onClose()
  }

  return (
    <Modal onClose={onClose} width={620} className="search-modal">
      <input
        className="search-input"
        placeholder="搜索页面标题、正文和附件内容…"
        value={q}
        autoFocus
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') setActive((a) => Math.min(a + 1, hits.length - 1))
          else if (e.key === 'ArrowUp') setActive((a) => Math.max(a - 1, 0))
          else if (e.key === 'Enter' && hits[active]) go(hits[active])
        }}
      />
      <div className="search-results">
        {q.trim() && hits.length === 0 && <div className="muted empty">没有找到相关页面</div>}
        {hits.map((h, i) => (
          <button key={h.id + (h.file_id ?? '')} className={`search-hit ${i === active ? 'active' : ''}`} onMouseEnter={() => setActive(i)} onClick={() => go(h)}>
            <span className="tree-icon">{h.icon || '📄'}</span>
            <span className="search-hit-body">
              <span className="search-hit-title">
                <Highlight text={pageTitle(h.title)} q={q.trim()} />
                {h.match === 'semantic' && (
                  <span className="search-file-tag semantic" title="内容语义相近（未必包含搜索词）">
                    语义相关
                  </span>
                )}
                {h.file_name && (
                  <span className="search-file-tag" title="命中附件中的文字">
                    📎 <Highlight text={h.file_name} q={q.trim()} />
                  </span>
                )}
              </span>
              {h.snippet && (
                <span className="muted small search-snippet">
                  <Highlight text={h.snippet} q={q.trim()} />
                </span>
              )}
            </span>
            <span className="muted small">{relativeTime(h.updated_at)}</span>
          </button>
        ))}
      </div>
    </Modal>
  )
}
