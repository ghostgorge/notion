import { useEffect, useMemo, useState } from 'react'
import { api, atLeast, LEVEL_NAMES, type Group, type Level, type PermissionEntry, type Sharing, type User } from '../lib/api'
import { useAuth } from '../lib/auth'
import { usePages } from '../lib/pages'
import { colorFor, initials, pageTitle, copyText } from '../lib/util'
import Modal from './Modal'
import ExternalShare from './ExternalShare'

const LEVELS: Exclude<Level, 'none'>[] = ['view', 'comment', 'edit', 'full']

export default function ShareDialog({ pageId, onClose, onChanged }: { pageId: string; onClose: () => void; onChanged: () => void }) {
  const { user } = useAuth()
  const { users: cached } = usePages()
  const [fresh, setFresh] = useState<User[] | null>(null)
  const users = useMemo(() => (fresh ? new Map(fresh.map((u) => [u.id, u])) : cached), [fresh, cached])
  const [sharing, setSharing] = useState<Sharing | null>(null)
  const [groups, setGroups] = useState<Group[]>([])
  const [entries, setEntries] = useState<PermissionEntry[]>([])
  const [mode, setMode] = useState<'inherit' | 'custom'>('inherit')
  const [pick, setPick] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    api.sharing(pageId).then((s) => {
      setSharing(s)
      setMode(s.mode)
      setEntries(s.entries)
    })
    api.groups().then(setGroups).catch(() => {})
    api.users().then(setFresh).catch(() => {})
  }, [pageId])

  const canManage = atLeast(sharing?.my_level, 'full')
  const dirty = useMemo(
    () => sharing && (mode !== sharing.mode || JSON.stringify(entries) !== JSON.stringify(sharing.entries)),
    [sharing, mode, entries],
  )

  const nameOf = (e: PermissionEntry) => {
    if (e.subject_type === 'everyone') return '全体成员'
    if (e.subject_type === 'user') return users.get(e.subject_id!)?.name ?? e.name ?? '（已删除）'
    return groups.find((g) => g.id === e.subject_id)?.name ?? e.name ?? '（已删除）'
  }

  const startCustom = () => {
    // 从当前生效的权限开始调整
    setMode('custom')
    if (!entries.some((e) => e.subject_type === 'user' && e.subject_id === user!.id) && user!.role !== 'admin') {
      setEntries([...entries, { subject_type: 'user', subject_id: user!.id, level: 'full' }])
    }
  }

  const add = () => {
    if (!pick) return
    const [type, id] = pick.split(':') as ['everyone' | 'user' | 'group', string]
    const subject_id = type === 'everyone' ? null : id
    if (entries.some((e) => e.subject_type === type && e.subject_id === subject_id)) return
    if (mode === 'inherit') startCustom()
    setEntries((list) => [...list, { subject_type: type, subject_id, level: 'edit' }])
    setPick('')
  }

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      const s = await api.setSharing(pageId, { mode, entries: mode === 'custom' ? entries.map(({ name: _n, ...e }) => e) : [] })
      setSharing(s)
      setMode(s.mode)
      setEntries(s.entries)
      onChanged()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title="共享与权限" onClose={onClose} width={560}>
      {!sharing ? (
        <div className="muted empty">加载中…</div>
      ) : (
        <>
          <div className="share-mode">
            {mode === 'inherit' ? (
              <p>
                沿用{sharing.inherited_from ? <>「{sharing.inherited_from.icon ?? ''}{pageTitle(sharing.inherited_from.title)}」</> : '团队空间'}的权限。
                {canManage && (
                  <button className="btn small" onClick={startCustom}>
                    单独设置
                  </button>
                )}
              </p>
            ) : (
              <p>
                此页面（及其子页面）使用单独的权限，不在列表中的人无法访问。
                {canManage && (
                  <button
                    className="btn small"
                    onClick={() => {
                      setMode('inherit')
                      setEntries(sharing.mode === 'inherit' ? sharing.entries : [])
                    }}
                  >
                    恢复为继承
                  </button>
                )}
              </p>
            )}
          </div>

          <div className="list share-list">
            {mode === 'inherit' && sharing.mode === 'custom' && <div className="muted small">保存后将沿用上级页面的权限</div>}
            {(mode === 'custom' || sharing.mode === 'inherit') &&
              entries.map((e, i) => (
                <div key={`${e.subject_type}:${e.subject_id}`} className="list-row">
                  <span className="avatar" style={{ background: e.subject_type === 'everyone' ? '#5b6070' : colorFor(e.subject_id ?? '') }}>
                    {e.subject_type === 'everyone' ? '全' : e.subject_type === 'group' ? '组' : initials(nameOf(e))}
                  </span>
                  <span className="grow">
                    {nameOf(e)}
                    {e.subject_type === 'user' && e.subject_id === user!.id && <span className="tag">我</span>}
                    {e.subject_type === 'group' && <span className="tag">团队</span>}
                  </span>
                  {canManage && mode === 'custom' ? (
                    <>
                      <select value={e.level} onChange={(ev) => setEntries(entries.map((x, j) => (j === i ? { ...x, level: ev.target.value as PermissionEntry['level'] } : x)))}>
                        {LEVELS.map((l) => (
                          <option key={l} value={l}>
                            {LEVEL_NAMES[l]}
                          </option>
                        ))}
                      </select>
                      <button className="icon-btn tiny" title="移除" onClick={() => setEntries(entries.filter((_, j) => j !== i))}>
                        ×
                      </button>
                    </>
                  ) : (
                    <span className="muted small">{LEVEL_NAMES[e.level]}</span>
                  )}
                </div>
              ))}
          </div>

          {canManage && (
            <div className="share-add">
              <select value={pick} onChange={(e) => setPick(e.target.value)}>
                <option value="">添加成员或团队…</option>
                <option value="everyone:">全体成员</option>
                <optgroup label="团队">
                  {groups.map((g) => (
                    <option key={g.id} value={`group:${g.id}`}>
                      {g.name}（{g.member_ids.length} 人）
                    </option>
                  ))}
                </optgroup>
                <optgroup label="成员">
                  {[...users.values()].filter((u) => u.is_active).map((u) => (
                    <option key={u.id} value={`user:${u.id}`}>
                      {u.name}（{u.email}）
                    </option>
                  ))}
                </optgroup>
              </select>
              <button className="btn small" onClick={add} disabled={!pick}>
                添加
              </button>
            </div>
          )}
          {!canManage && <p className="muted small">你的权限为「{LEVEL_NAMES[sharing.my_level]}」，需要「完全控制」才能修改共享设置。</p>}
          {error && <div className="form-error">{error}</div>}
          <ExternalShare pageId={pageId} canManage={canManage} />
          <div className="form-actions">
            <button
              className="btn"
              onClick={() => {
                copyText(`${location.origin}/p/${pageId}`)
              }}
            >
              复制内部链接
            </button>
            {canManage && (
              <button className="btn primary" disabled={!dirty || saving} onClick={save}>
                {saving ? '保存中…' : '保存'}
              </button>
            )}
          </div>
        </>
      )}
    </Modal>
  )
}
