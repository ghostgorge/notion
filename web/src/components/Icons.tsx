// 用内联 SVG 代替特殊字符图标，避免内网终端缺少字体时显示异常
export function Chevron({ open }: { open: boolean }) {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" style={{ transform: open ? 'rotate(90deg)' : undefined, transition: 'transform .12s' }} aria-hidden>
      <path d="M4.5 2.5 8 6l-3.5 3.5" stroke="currentColor" strokeWidth="1.6" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function Grip() {
  return (
    <svg width="12" height="16" viewBox="0 0 12 16" aria-hidden>
      {[3, 8, 13].map((y) => [3.5, 8.5].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.4" fill="currentColor" />))}
    </svg>
  )
}
