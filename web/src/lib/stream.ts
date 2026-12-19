import { tokenStore } from './api'

/** POST 一个 SSE 接口，逐条回调 data 中的 JSON；遇到 [DONE] 结束。 */
export async function streamSSE(path: string, body: unknown, onData: (obj: Record<string, unknown>) => void, signal?: AbortSignal) {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'text/event-stream' }
  const token = tokenStore.get()
  if (token) headers.Authorization = `Bearer ${token}`
  const resp = await fetch(path, { method: 'POST', headers, body: JSON.stringify(body), signal, credentials: 'same-origin' })
  if (!resp.ok || !resp.body) {
    let message = `请求失败（${resp.status}）`
    try {
      const data = await resp.json()
      if (typeof data.detail === 'string') message = data.detail
    } catch {
      /* 非 JSON */
    }
    throw new Error(message)
  }
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    let idx
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const event = buf.slice(0, idx)
      buf = buf.slice(idx + 2)
      for (const line of event.split('\n')) {
        if (!line.startsWith('data:')) continue
        const data = line.slice(5).trim()
        if (data === '[DONE]') return
        try {
          onData(JSON.parse(data))
        } catch {
          /* 忽略无法解析的片段 */
        }
      }
    }
  }
}
