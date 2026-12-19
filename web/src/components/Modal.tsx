import { useEffect, type ReactNode } from 'react'

export default function Modal({
  title,
  onClose,
  children,
  width = 560,
  className = '',
}: {
  title?: string
  onClose: () => void
  children: ReactNode
  width?: number
  className?: string
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="modal-backdrop" onMouseDown={onClose}>
      <div className={`modal ${className}`} style={{ width }} onMouseDown={(e) => e.stopPropagation()}>
        {title && (
          <div className="modal-head">
            <h2>{title}</h2>
            <button className="icon-btn" onClick={onClose} aria-label="关闭">
              ✕
            </button>
          </div>
        )}
        {children}
      </div>
    </div>
  )
}
