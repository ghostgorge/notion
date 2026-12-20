import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, type GraphData, type GraphNode } from '../lib/api'
import { usePrefs } from '../lib/prefs'
import { pageTitle } from '../lib/util'
import Modal from './Modal'

interface SimNode extends GraphNode {
  x: number
  y: number
  vx: number
  vy: number
  r: number
  fixed: boolean
}

interface Sim {
  nodes: SimNode[]
  edges: { s: SimNode; t: SimNode; kind: string }[]
  neighbors: Map<string, Set<string>>
  alpha: number
}

function buildSim(data: GraphData, centerId?: string): Sim {
  const nodes = data.nodes.map((n, i): SimNode => {
    const angle = i * 2.399963 // 黄金角，初始位置均匀散开
    const dist = 12 * Math.sqrt(i + 1)
    return { ...n, x: Math.cos(angle) * dist, y: Math.sin(angle) * dist, vx: 0, vy: 0, r: 4 + Math.sqrt(n.degree) * 1.8, fixed: false }
  })
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const center = centerId ? byId.get(centerId) : undefined
  if (center) {
    center.x = 0
    center.y = 0
    center.r += 3
  }
  const edges = data.edges.flatMap((e) => {
    const s = byId.get(e.source)
    const t = byId.get(e.target)
    return s && t ? [{ s, t, kind: e.kind }] : []
  })
  const neighbors = new Map<string, Set<string>>()
  for (const e of edges) {
    if (!neighbors.has(e.s.id)) neighbors.set(e.s.id, new Set())
    if (!neighbors.has(e.t.id)) neighbors.set(e.t.id, new Set())
    neighbors.get(e.s.id)!.add(e.t.id)
    neighbors.get(e.t.id)!.add(e.s.id)
  }
  return { nodes, edges, neighbors, alpha: 1 }
}

/** 一步力导向布局：斥力（网格近似，O(n)）+ 链接弹簧 + 向心力 */
function tick(sim: Sim) {
  const { nodes, edges } = sim
  const alpha = sim.alpha
  const cell = 130
  const grid = new Map<string, SimNode[]>()
  for (const n of nodes) {
    const key = `${Math.floor(n.x / cell)},${Math.floor(n.y / cell)}`
    let list = grid.get(key)
    if (!list) grid.set(key, (list = []))
    list.push(n)
  }
  for (const n of nodes) {
    const gx = Math.floor(n.x / cell)
    const gy = Math.floor(n.y / cell)
    for (let dx = -1; dx <= 1; dx++)
      for (let dy = -1; dy <= 1; dy++) {
        const list = grid.get(`${gx + dx},${gy + dy}`)
        if (!list) continue
        for (const m of list) {
          if (m === n) continue
          let ddx = n.x - m.x
          let ddy = n.y - m.y
          let d2 = ddx * ddx + ddy * ddy
          if (d2 < 0.01) {
            ddx = Math.random() - 0.5
            ddy = Math.random() - 0.5
            d2 = 0.5
          }
          if (d2 > cell * cell) continue
          const f = (2200 / d2) * alpha
          n.vx += ddx * f * 0.05
          n.vy += ddy * f * 0.05
        }
      }
  }
  for (const e of edges) {
    const dx = e.t.x - e.s.x
    const dy = e.t.y - e.s.y
    const d = Math.sqrt(dx * dx + dy * dy) || 1
    const rest = e.kind === 'tag' ? 50 : 70
    const f = ((d - rest) / d) * 0.06 * alpha
    e.s.vx += dx * f
    e.s.vy += dy * f
    e.t.vx -= dx * f
    e.t.vy -= dy * f
  }
  for (const n of nodes) {
    n.vx -= n.x * 0.0025 * alpha
    n.vy -= n.y * 0.0025 * alpha
    if (n.fixed) {
      n.vx = n.vy = 0
      continue
    }
    n.vx *= 0.6
    n.vy *= 0.6
    n.x += Math.max(-30, Math.min(30, n.vx))
    n.y += Math.max(-30, Math.min(30, n.vy))
  }
  sim.alpha = Math.max(0, sim.alpha * 0.985)
}

interface Props {
  centerId?: string
  compact?: boolean
  onNavigate?: () => void
}

/** 关系图谱：页面是点，[[链接]] 是线；可选把标签也作为节点。拖动画布平移，滚轮缩放，拖动节点调整位置，点击打开。 */
export function Graph({ centerId, compact = false, onNavigate }: Props) {
  const navigate = useNavigate()
  const prefs = usePrefs()
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const [data, setData] = useState<GraphData | null>(null)
  const [error, setError] = useState('')
  const [withTags, setWithTags] = useState(false)
  const [orphans, setOrphans] = useState(!centerId)
  const [depth, setDepth] = useState(1)
  const [filter, setFilter] = useState('')
  const [hoverTitle, setHoverTitle] = useState<string | null>(null)
  const view = useRef({ x: 0, y: 0, k: 1 })
  const hover = useRef<SimNode | null>(null)
  const simRef = useRef<Sim | null>(null)
  const filterRef = useRef('')
  filterRef.current = filter.trim().toLowerCase()

  useEffect(() => {
    setError('')
    api
      .graph({ pageId: centerId, depth: centerId ? depth : undefined, tags: withTags, orphans })
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : '加载失败'))
  }, [centerId, depth, withTags, orphans])

  const sim = useMemo(() => (data ? buildSim(data, centerId) : null), [data, centerId])
  simRef.current = sim

  useEffect(() => {
    const canvas = canvasRef.current
    const wrap = wrapRef.current
    if (!canvas || !wrap || !sim) return
    const ctx = canvas.getContext('2d')!
    let frame = 0
    let width = 0
    let height = 0
    const dpr = window.devicePixelRatio || 1
    const resize = () => {
      width = wrap.clientWidth
      height = wrap.clientHeight
      canvas.width = width * dpr
      canvas.height = height * dpr
      canvas.style.width = `${width}px`
      canvas.style.height = `${height}px`
    }
    resize()
    const ro = new ResizeObserver(resize)
    ro.observe(wrap)
    view.current = { x: 0, y: 0, k: sim.nodes.length > 300 ? 0.6 : 1 }

    const css = getComputedStyle(document.documentElement)
    const color = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback
    const colors = {
      node: color('--graph-node', '#7b80c9'),
      center: color('--accent', '#3b3fb6'),
      tag: color('--ok', '#1f9d6b'),
      row: color('--text-3', '#9095a3'),
      edge: color('--graph-edge', 'rgba(120,124,150,0.35)'),
      text: color('--text-2', '#5b6070'),
      dim: color('--graph-dim', 'rgba(150,150,160,0.18)'),
    }

    // 预热若干步，避免一打开就剧烈抖动
    for (let i = 0; i < Math.min(120, 30000 / Math.max(sim.nodes.length, 1)); i++) tick(sim)

    const draw = () => {
      if (sim.alpha > 0.005) tick(sim)
      const { x: ox, y: oy, k } = view.current
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, width, height)
      ctx.translate(width / 2 + ox, height / 2 + oy)
      ctx.scale(k, k)
      const h = hover.current
      const near = h ? sim.neighbors.get(h.id) ?? new Set<string>() : null
      const q = filterRef.current
      const match = (n: SimNode) => !q || n.title.toLowerCase().includes(q)
      const lit = (n: SimNode) => (h ? n === h || near!.has(n.id) : match(n))

      ctx.lineWidth = 1 / Math.max(k, 0.5)
      for (const e of sim.edges) {
        const on = h ? e.s === h || e.t === h : !q || (match(e.s) && match(e.t))
        ctx.strokeStyle = on && h ? colors.center : on ? colors.edge : colors.dim
        ctx.beginPath()
        ctx.moveTo(e.s.x, e.s.y)
        ctx.lineTo(e.t.x, e.t.y)
        ctx.stroke()
      }
      for (const n of sim.nodes) {
        ctx.fillStyle = !lit(n) ? colors.dim : n.id === centerId ? colors.center : n.kind === 'tag' ? colors.tag : n.kind === 'row' ? colors.row : colors.node
        ctx.beginPath()
        if (n.kind === 'tag') ctx.rect(n.x - n.r * 0.8, n.y - n.r * 0.8, n.r * 1.6, n.r * 1.6)
        else ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2)
        ctx.fill()
      }
      const few = sim.nodes.length <= 25
      ctx.font = `${12 / Math.max(k, 0.6)}px sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'top'
      for (const n of sim.nodes) {
        const show = (h ? lit(n) : few || k > 1.6 || n.degree >= 2 || n.kind === 'tag' || n.id === centerId || (q && match(n))) && lit(n)
        if (!show) continue
        ctx.fillStyle = colors.text
        const label = n.kind === 'tag' ? n.title : pageTitle(n.title)
        ctx.fillText(label.length > 24 ? `${label.slice(0, 23)}…` : label, n.x, n.y + n.r + 3)
      }
      frame = requestAnimationFrame(draw)
    }
    frame = requestAnimationFrame(draw)
    return () => {
      cancelAnimationFrame(frame)
      ro.disconnect()
    }
  }, [sim, centerId, prefs.theme])

  // 交互：平移、缩放、拖动节点、悬停、点击
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const toWorld = (cx: number, cy: number) => {
      const rect = canvas.getBoundingClientRect()
      const { x, y, k } = view.current
      return { x: (cx - rect.left - rect.width / 2 - x) / k, y: (cy - rect.top - rect.height / 2 - y) / k }
    }
    const pick = (cx: number, cy: number) => {
      const s = simRef.current
      if (!s) return null
      const p = toWorld(cx, cy)
      let best: SimNode | null = null
      let bestD = Infinity
      for (const n of s.nodes) {
        const d = (n.x - p.x) ** 2 + (n.y - p.y) ** 2
        const reach = (n.r + 4 / view.current.k) ** 2
        if (d < reach && d < bestD) {
          best = n
          bestD = d
        }
      }
      return best
    }
    let drag: { node: SimNode | null; sx: number; sy: number; ox: number; oy: number; moved: boolean } | null = null
    const down = (e: PointerEvent) => {
      const node = pick(e.clientX, e.clientY)
      drag = { node, sx: e.clientX, sy: e.clientY, ox: view.current.x, oy: view.current.y, moved: false }
      if (node) node.fixed = true
      canvas.setPointerCapture(e.pointerId)
    }
    const move = (e: PointerEvent) => {
      if (drag) {
        const dx = e.clientX - drag.sx
        const dy = e.clientY - drag.sy
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true
        if (drag.node) {
          const p = toWorld(e.clientX, e.clientY)
          drag.node.x = p.x
          drag.node.y = p.y
          if (simRef.current) simRef.current.alpha = Math.max(simRef.current.alpha, 0.3)
        } else {
          view.current.x = drag.ox + dx
          view.current.y = drag.oy + dy
        }
        return
      }
      const node = pick(e.clientX, e.clientY)
      if (node !== hover.current) {
        hover.current = node
        canvas.style.cursor = node ? 'pointer' : 'grab'
        setHoverTitle(node ? (node.kind === 'tag' ? node.title : pageTitle(node.title)) : null)
      }
    }
    const up = () => {
      if (drag?.node) {
        drag.node.fixed = false
        if (!drag.moved) {
          const n = drag.node
          onNavigate?.()
          navigate(n.kind === 'tag' ? `/tags/${n.id.slice(4)}` : `/p/${n.id}`)
        }
      }
      drag = null
    }
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      const rect = canvas.getBoundingClientRect()
      const v = view.current
      const k = Math.min(4, Math.max(0.15, v.k * Math.exp(-e.deltaY * 0.0015)))
      const cx = e.clientX - rect.left - rect.width / 2
      const cy = e.clientY - rect.top - rect.height / 2
      v.x = cx - ((cx - v.x) * k) / v.k
      v.y = cy - ((cy - v.y) * k) / v.k
      v.k = k
    }
    canvas.addEventListener('pointerdown', down)
    canvas.addEventListener('pointermove', move)
    canvas.addEventListener('pointerup', up)
    canvas.addEventListener('wheel', wheel, { passive: false })
    return () => {
      canvas.removeEventListener('pointerdown', down)
      canvas.removeEventListener('pointermove', move)
      canvas.removeEventListener('pointerup', up)
      canvas.removeEventListener('wheel', wheel)
    }
  }, [navigate, onNavigate])

  const pages = data?.nodes.filter((n) => n.kind !== 'tag').length ?? 0
  const links = data?.edges.filter((e) => e.kind === 'link').length ?? 0

  return (
    <div className={`graph ${compact ? 'compact' : ''}`}>
      <div className="graph-toolbar">
        <input className="graph-filter" placeholder="筛选页面…" value={filter} onChange={(e) => setFilter(e.target.value)} />
        {centerId && (
          <label className="graph-opt">
            深度
            <select value={depth} onChange={(e) => setDepth(Number(e.target.value))}>
              <option value={1}>1 层</option>
              <option value={2}>2 层</option>
              <option value={3}>3 层</option>
            </select>
          </label>
        )}
        <label className="graph-opt">
          <input type="checkbox" checked={withTags} onChange={(e) => setWithTags(e.target.checked)} />
          显示标签
        </label>
        {!centerId && (
          <label className="graph-opt">
            <input type="checkbox" checked={orphans} onChange={(e) => setOrphans(e.target.checked)} />
            孤立页面
          </label>
        )}
        <span className="grow" />
        <span className="muted small">
          {hoverTitle ?? `${pages} 个页面 · ${links} 条链接${data?.truncated ? '（已截断）' : ''}`}
        </span>
        <button
          className="btn small"
          title="重新布局"
          onClick={() => {
            if (simRef.current) simRef.current.alpha = 1
            view.current = { x: 0, y: 0, k: view.current.k }
          }}
        >
          重新布局
        </button>
      </div>
      <div className="graph-canvas" ref={wrapRef}>
        {error && <div className="graph-empty">{error}</div>}
        {data && data.nodes.length === 0 && <div className="graph-empty muted">还没有页面之间的链接。在正文中输入「[[」即可链接到其他页面。</div>}
        <canvas ref={canvasRef} />
      </div>
    </div>
  )
}

/** 全局关系图谱页面（/graph） */
export default function GraphPage() {
  const [params] = useSearchParams()
  const center = params.get('page') ?? undefined
  return (
    <div className="page graph-page">
      <header className="page-bar">
        <nav className="breadcrumbs">
          <span className="current">🕸 关系图谱</span>
        </nav>
        <span className="muted small">拖动画布平移 · 滚轮缩放 · 点击节点打开页面</span>
      </header>
      <Graph centerId={center} />
    </div>
  )
}

/** 页面内的局部图谱（以当前页面为中心） */
export function LocalGraphDialog({ pageId, onClose }: { pageId: string; onClose: () => void }) {
  return (
    <Modal title="局部关系图谱" onClose={onClose} width={860} className="graph-modal">
      <Graph centerId={pageId} compact onNavigate={onClose} />
    </Modal>
  )
}
