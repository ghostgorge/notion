import { useNavigate } from 'react-router-dom'
import { usePages } from '../lib/pages'
import type { DialogName, NewTarget } from './Layout'

/** 「新建」菜单：页面 / 数据库 / 从模板 / 导入。 */
export default function NewMenu({
  target,
  open,
  onClose,
  className = '',
}: {
  target: NewTarget
  open: (d: DialogName, t?: NewTarget) => void
  onClose: () => void
  className?: string
}) {
  const { createPage } = usePages()
  const navigate = useNavigate()
  const create = async (kind: 'doc' | 'database') => {
    onClose()
    try {
      const p = await createPage(target.parentId, { kind, private: target.private })
      navigate(`/p/${p.id}`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '新建失败')
    }
  }
  return (
    <div className={`popover new-menu ${className}`} onMouseLeave={onClose} onClick={(e) => e.stopPropagation()}>
      <button onClick={() => create('doc')}>
        <span className="nav-icon">📄</span>空白页面
      </button>
      <button onClick={() => create('database')}>
        <span className="nav-icon">🗃</span>数据库（表格 / 看板 / 日历）
      </button>
      <button onClick={() => { onClose(); open('templates', target) }}>
        <span className="nav-icon">🧩</span>从模板新建…
      </button>
      <button onClick={() => { onClose(); open('import', target) }}>
        <span className="nav-icon">⇪</span>导入 Markdown / Word / Excel / 笔记库…
      </button>
    </div>
  )
}
