import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type BuiltinTemplate, type Page } from '../lib/api'
import { usePages } from '../lib/pages'
import { pageTitle } from '../lib/util'
import Modal from './Modal'
import type { NewTarget } from './Layout'

export default function TemplatesDialog({ target, onClose }: { target: NewTarget; onClose: () => void }) {
  const [data, setData] = useState<{ builtin: BuiltinTemplate[]; custom: Page[] } | null>(null)
  const [busy, setBusy] = useState(false)
  const { createPage } = usePages()
  const navigate = useNavigate()

  useEffect(() => {
    api.templates().then(setData)
  }, [])

  const use = async (template: string) => {
    if (busy) return
    setBusy(true)
    try {
      const p = await createPage(target.parentId, { template, private: target.private })
      onClose()
      navigate(`/p/${p.id}`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '创建失败')
      setBusy(false)
    }
  }

  return (
    <Modal title="从模板新建" onClose={onClose} width={720}>
      {!data && <div className="muted empty">加载中…</div>}
      {data && (
        <>
          <h4 className="group-title">文档模板</h4>
          <div className="template-grid">
            {data.builtin.filter((t) => t.kind === 'doc').map((t) => (
              <TemplateCard key={t.key} icon={t.icon} name={t.name} desc={t.description} onClick={() => use(`builtin:${t.key}`)} />
            ))}
          </div>
          <h4 className="group-title">数据库模板</h4>
          <div className="template-grid">
            {data.builtin.filter((t) => t.kind === 'database').map((t) => (
              <TemplateCard key={t.key} icon={t.icon} name={t.name} desc={t.description} onClick={() => use(`builtin:${t.key}`)} />
            ))}
          </div>
          <h4 className="group-title">团队模板</h4>
          {data.custom.length === 0 ? (
            <p className="muted small">在任意页面的「⋯」菜单中选择「设为模板」，即可在这里复用。</p>
          ) : (
            <div className="template-grid">
              {data.custom.map((p) => (
                <TemplateCard
                  key={p.id}
                  icon={p.icon || (p.kind === 'database' ? '🗃' : '📄')}
                  name={pageTitle(p.title)}
                  desc={p.kind === 'database' ? '数据库' : '文档'}
                  onClick={() => use(p.id)}
                />
              ))}
            </div>
          )}
        </>
      )}
    </Modal>
  )
}

function TemplateCard({ icon, name, desc, onClick }: { icon: string; name: string; desc: string; onClick: () => void }) {
  return (
    <button className="template-card" onClick={onClick}>
      <span className="template-icon">{icon}</span>
      <span className="template-name">{name}</span>
      <span className="muted small">{desc}</span>
    </button>
  )
}
