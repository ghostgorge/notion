// 协同压力测试：EDITORS 个客户端同时编辑同一个页面（最坏情况），统计同步延迟并校验最终一致性；
// 同时由 READERS 个虚拟用户访问 HTTP 接口，模拟在线浏览的人。
// 客户端分布在多个子进程中（每个进程 PER_WORKER 个），避免压测脚本自身成为瓶颈。
//
//   BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... EDITORS=100 READERS=300 node load.mjs
import { fork } from 'node:child_process'
import { createHash } from 'node:crypto'
import * as Y from 'yjs'
import { WebsocketProvider } from 'y-websocket'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const pct = (arr, p) => {
  if (!arr.length) return '-'
  const s = [...arr].sort((a, b) => a - b)
  return s[Math.min(s.length - 1, Math.floor((p / 100) * s.length))]
}

if (process.env.LOAD_WORKER) await worker()
else await main()

// ------------------------------------------------------------------ 子进程：一组编辑者
async function worker() {
  process.setMaxListeners(0)
  const { ws, pageId, token, first, count, edits, expected } = JSON.parse(process.env.LOAD_WORKER)
  const clients = []
  for (let i = first; i < first + count; i++) {
    const doc = new Y.Doc()
    const provider = new WebsocketProvider(ws, pageId, doc, { params: { token }, disableBc: true })
    provider.awareness.setLocalStateField('user', { name: `压测用户${i}`, color: '#3b3fb6' })
    clients.push({ i, doc, provider, frag: doc.getXmlFragment('default') })
  }
  await Promise.all(clients.map((c) => new Promise((r) => (c.provider.synced ? r() : c.provider.once('sync', r)))))

  // 本进程第一个客户端负责记录「其他客户端的编辑」到达自己的延迟
  const latencies = []
  clients[0].frag.observeDeep((events, tr) => {
    if (tr.local) return
    const now = Date.now()
    for (const e of events)
      for (const d of e.changes.delta)
        for (const node of d.insert ?? []) {
          const m = /@(\d+)$/.exec(node.toString().replace(/<[^>]+>/g, ''))
          if (m) latencies.push(now - Number(m[1]))
        }
  })

  process.send({ type: 'ready' })
  await new Promise((r) => process.once('message', r))

  await Promise.all(
    clients.map(async (c) => {
      for (let k = 0; k < edits; k++) {
        await sleep(200 + Math.random() * 600)
        const p = new Y.XmlElement('paragraph')
        p.insert(0, [new Y.XmlText(`用户${c.i}-第${k}次@${Date.now()}`)])
        c.frag.insert(c.frag.length, [p])
      }
    }),
  )
  const deadline = Date.now() + 30000
  while (Date.now() < deadline && !clients.every((c) => c.frag.length === expected)) await sleep(100)

  const hashes = clients.map((c) => createHash('sha1').update(c.frag.toString()).digest('hex'))
  process.send({ type: 'done', latencies, hashes, complete: clients.filter((c) => c.frag.length === expected).length })
  clients.forEach((c) => c.provider.destroy())
  await sleep(200)
  process.exit(0)
}

// ------------------------------------------------------------------ 主进程
async function main() {
  const BASE = process.env.BASE_URL ?? 'http://localhost'
  const EDITORS = Number(process.env.EDITORS ?? 100)
  const EDITS = Number(process.env.EDITS ?? 10)
  const READERS = Number(process.env.READERS ?? 300)
  const PER_WORKER = Number(process.env.PER_WORKER ?? 20)

  const login = await fetch(`${BASE}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: process.env.ADMIN_EMAIL, password: process.env.ADMIN_PASSWORD }),
  })
  if (!login.ok) throw new Error(`登录失败 ${login.status}`)
  const { token } = await login.json()
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }
  const page = await (
    await fetch(`${BASE}/api/pages`, { method: 'POST', headers: auth, body: JSON.stringify({ title: `压测 ${new Date().toISOString()}` }) })
  ).json()
  console.log(`页面 ${page.id}：${EDITORS} 人同时编辑（每人 ${EDITS} 次），${READERS} 人同时浏览`)

  const expected = EDITORS * EDITS
  const workers = []
  for (let first = 0; first < EDITORS; first += PER_WORKER) {
    const cfg = { ws: BASE.replace(/^http/, 'ws') + '/collab', pageId: page.id, token, first, count: Math.min(PER_WORKER, EDITORS - first), edits: EDITS, expected }
    const child = fork(new URL(import.meta.url).pathname, [], { env: { ...process.env, LOAD_WORKER: JSON.stringify(cfg) } })
    const ready = new Promise((r) => child.on('message', (m) => m.type === 'ready' && r()))
    const done = new Promise((r) => child.on('message', (m) => m.type === 'done' && r(m)))
    workers.push({ child, ready, done })
  }
  const t0 = Date.now()
  await Promise.all(workers.map((w) => w.ready))
  console.log(`全部连接并完成首次同步：${Date.now() - t0} ms（${workers.length} 个压测进程）`)

  // 浏览用户：每 1~3 秒打开一次页面
  const httpTimes = []
  let httpErrors = 0
  let reading = true
  const readerLoop = async () => {
    await sleep(Math.random() * 2000)
    while (reading) {
      const s = Date.now()
      try {
        const r = await fetch(`${BASE}/api/pages/${page.id}`, { headers: auth })
        if (!r.ok) httpErrors++
        await r.arrayBuffer()
      } catch {
        httpErrors++
      }
      httpTimes.push(Date.now() - s)
      await sleep(1000 + Math.random() * 2000)
    }
  }
  const readers = Array.from({ length: READERS }, readerLoop)

  workers.forEach((w) => w.child.send('go'))
  const results = await Promise.all(workers.map((w) => w.done))
  reading = false
  await Promise.all(readers)

  const latencies = results.flatMap((r) => r.latencies)
  const hashes = new Set(results.flatMap((r) => r.hashes))
  const complete = results.reduce((n, r) => n + r.complete, 0)
  console.log(`协同同步延迟：p50 ${pct(latencies, 50)} ms，p95 ${pct(latencies, 95)} ms，p99 ${pct(latencies, 99)} ms，max ${latencies.length ? Math.max(...latencies) : '-'} ms（采样 ${latencies.length} 条）`)
  console.log(`浏览请求：${httpTimes.length} 次，p50 ${pct(httpTimes, 50)} ms，p95 ${pct(httpTimes, 95)} ms，失败 ${httpErrors}`)
  console.log(`收齐全部 ${expected} 段的客户端：${complete}/${EDITORS}`)
  console.log(`各客户端内容一致：${hashes.size === 1 ? '是' : `否（${hashes.size} 种）`}`)

  await sleep(4000) // 等待协同服务写回数据库
  const q = encodeURIComponent(`用户${EDITORS - 1}-第${EDITS - 1}次`)
  const hits = await (await fetch(`${BASE}/api/search?q=${q}`, { headers: auth })).json()
  const persisted = hits.some((h) => h.id === page.id)
  console.log(`已写入数据库：${persisted ? '是' : '否'}`)
  await fetch(`${BASE}/api/pages/${page.id}`, { method: 'DELETE', headers: auth })

  const ok = hashes.size === 1 && complete === EDITORS && persisted && httpErrors === 0
  console.log(ok ? '\n✔ 压测通过' : '\n✘ 压测未通过')
  process.exit(ok ? 0 : 1)
}
