import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { renderMarkdown } from '../lib/markdown'
import { usePages } from '../lib/pages'
import { streamSSE } from '../lib/stream'
import { pageTitle } from '../lib/util'
import Modal from './Modal'

interface Source {
  n: number
  page_id: string
  title: string
  icon: string | null
  file_id: string | null
  file_name: string | null
  snippet: string
  match: string[]
}

interface Turn {
  question: string
  answer: string
  sources: Source[]
  status: 'searching' | 'answering' | 'done' | 'error'
}

const EXAMPLES = ['出差住宿的报销标准是多少？', '新员工入职第一周需要做什么？', '最近的项目周报里有哪些风险？']

/** 把回答中的 [1] [2] 变成可点击的引用标记 */
function withCitations(html: string, max: number): string {
  return html.replace(/\[(\d{1,2})\]/g, (m, n) => (Number(n) >= 1 && Number(n) <= max ? `<button class="cite" data-n="${n}">${n}</button>` : m))
}

export default function AskDialog({ scopeId, onClose }: { scopeId?: string | null; onClose: () => void }) {
  const { byId } = usePages()
  const navigate = useNavigate()
  const [turns, setTurns] = useState<Turn[]>([])
  const [q, setQ] = useState('')
  const [scoped, setScoped] = useState(!!scopeId)
  const abort = useRef<AbortController | null>(null)
  const bottom = useRef<HTMLDivElement>(null)
  const busy = turns.some((t) => t.status === 'searching' || t.status === 'answering')
  const scope = scopeId ? byId.get(scopeId) : undefined

  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'end' })
  }, [turns])

  const update = (i: number, patch: Partial<Turn>) => setTurns((ts) => ts.map((t, j) => (j === i ? { ...t, ...patch } : t)))

  const ask = async (question: string) => {
    question = question.trim()
    if (!question || busy) return
    setQ('')
    const history = turns
      .filter((t) => t.status === 'done')
      .slice(-4)
      .flatMap((t) => [
        { role: 'user', content: t.question },
        { role: 'assistant', content: t.answer },
      ])
    const index = turns.length
    setTurns((ts) => [...ts, { question, answer: '', sources: [], status: 'searching' }])
    abort.current = new AbortController()
    let answer = ''
    try {
      await streamSSE(
        '/api/ai/ask',
        { question, history, page_id: scoped && scopeId ? scopeId : null },
        (d) => {
          if (Array.isArray(d.sources)) update(index, { sources: d.sources as Source[], status: 'answering' })
          if (typeof d.content === 'string') {
            answer += d.content
            update(index, { answer })
          }
          if (typeof d.error === 'string') update(index, { answer: answer + `\n\n> ${d.error}`, status: 'error' })
        },
        abort.current.signal,
      )
      setTurns((ts) => ts.map((t, j) => (j === index && t.status !== 'error' ? { ...t, status: 'done' } : t)))
    } catch (err) {
      if ((err as Error).name === 'AbortError') {
        update(index, { status: 'done', answer: answer || '（已停止）' })
        return
      }
      update(index, { answer: err instanceof Error ? err.message : '请求失败', status: 'error' })
    }
  }

  const open = (s: Source) => {
    navigate(`/p/${s.page_id}`)
    onClose()
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    ask(q)
  }

  return (
    <Modal title="✨ 知识问答" onClose={onClose} width={820} className="ask-modal">
      <div className="ask-body">
        {turns.length === 0 && (
          <div className="ask-empty">
            <p className="muted">根据你有权查看的文档、数据库和附件内容回答问题，并标注出处。</p>
            <div className="ask-examples">
              {EXAMPLES.map((e) => (
                <button key={e} className="btn small" onClick={() => ask(e)}>
                  {e}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t, i) => (
          <div key={i} className="ask-turn">
            <div className="ask-q">{t.question}</div>
            <div className="ask-a">
              {t.status === 'searching' && <div className="muted">正在检索知识库…</div>}
              {t.answer && (
                <div
                  className="ask-answer md"
                  onClick={(e) => {
                    const n = (e.target as HTMLElement).closest('.cite')?.getAttribute('data-n')
                    const s = n ? t.sources.find((x) => x.n === Number(n)) : undefined
                    if (s) open(s)
                  }}
                  dangerouslySetInnerHTML={{ __html: withCitations(renderMarkdown(t.answer), t.sources.length) }}
                />
              )}
              {t.status === 'answering' && !t.answer && <div className="muted">正在生成回答…</div>}
              {t.sources.length > 0 && (
                <div className="ask-sources">
                  <div className="muted small">参考资料</div>
                  {t.sources.map((s) => (
                    <button key={s.n} className="ask-source" onClick={() => open(s)} title={s.snippet}>
                      <span className="cite static">{s.n}</span>
                      <span className="ask-source-title">
                        {s.icon || '📄'} {pageTitle(s.title)}
                        {s.file_name && <span className="muted"> · 📎 {s.file_name}</span>}
                      </span>
                      <span className="muted small ask-source-snippet">{s.snippet}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        ))}
        <div ref={bottom} />
      </div>
      <form className="ask-input" onSubmit={submit}>
        {scope && (
          <label className="ask-scope check">
            <input type="checkbox" checked={scoped} onChange={(e) => setScoped(e.target.checked)} />
            只在「{pageTitle(scope.title)}」及其子页面中查找
          </label>
        )}
        <div className="ask-row">
          <textarea
            value={q}
            rows={2}
            autoFocus
            placeholder="输入问题，Enter 发送，Shift + Enter 换行"
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                ask(q)
              }
            }}
          />
          {busy ? (
            <button type="button" className="btn" onClick={() => abort.current?.abort()}>
              停止
            </button>
          ) : (
            <button className="btn primary" disabled={!q.trim()}>
              提问
            </button>
          )}
        </div>
      </form>
    </Modal>
  )
}
