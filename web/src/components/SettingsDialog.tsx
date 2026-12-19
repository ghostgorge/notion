import { useEffect, useState, type FormEvent } from 'react'
import { api, type User } from '../lib/api'
import { useAuth } from '../lib/auth'
import { colorFor, initials, relativeTime } from '../lib/util'
import Modal from './Modal'

type Tab = 'account' | 'members'

export default function SettingsDialog({ onClose }: { onClose: () => void }) {
  const { user } = useAuth()
  const [tab, setTab] = useState<Tab>('account')
  return (
    <Modal title="设置" onClose={onClose} width={720}>
      <div className="tabs">
        <button className={tab === 'account' ? 'active' : ''} onClick={() => setTab('account')}>
          我的账号
        </button>
        <button className={tab === 'members' ? 'active' : ''} onClick={() => setTab('members')}>
          成员{user?.role === 'admin' ? '管理' : ''}
        </button>
      </div>
      {tab === 'account' ? <AccountTab /> : <MembersTab />}
    </Modal>
  )
}

function AccountTab() {
  const { user, setUser } = useAuth()
  const [name, setName] = useState(user!.name)
  const [oldPw, setOldPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [msg, setMsg] = useState('')

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setMsg('')
    try {
      const body: Record<string, string> = {}
      if (name !== user!.name) body.name = name
      if (newPw) {
        body.old_password = oldPw
        body.new_password = newPw
      }
      const updated = await api.updateMe(body)
      setUser(updated)
      setOldPw('')
      setNewPw('')
      setMsg('已保存')
    } catch (err) {
      setMsg(err instanceof Error ? err.message : '保存失败')
    }
  }

  return (
    <form className="form" onSubmit={save}>
      <label>
        邮箱
        <input value={user!.email} disabled />
      </label>
      <label>
        显示名称
        <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={100} />
      </label>
      <fieldset>
        <legend>修改密码（不修改请留空）</legend>
        <label>
          原密码
          <input type="password" value={oldPw} onChange={(e) => setOldPw(e.target.value)} />
        </label>
        <label>
          新密码（至少 8 位）
          <input type="password" value={newPw} onChange={(e) => setNewPw(e.target.value)} minLength={8} />
        </label>
      </fieldset>
      <div className="form-actions">
        {msg && <span className="muted">{msg}</span>}
        <button className="btn primary">保存</button>
      </div>
    </form>
  )
}

function MembersTab() {
  const { user: me } = useAuth()
  const isAdmin = me?.role === 'admin'
  const [users, setUsers] = useState<User[]>([])
  const [adding, setAdding] = useState(false)
  const [form, setForm] = useState({ email: '', name: '', password: '', role: 'member' })
  const [error, setError] = useState('')

  const load = () => api.users().then(setUsers)
  useEffect(() => {
    load()
  }, [])

  const create = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await api.createUser(form)
      setForm({ email: '', name: '', password: '', role: 'member' })
      setAdding(false)
      load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建失败')
    }
  }

  const patch = async (u: User, body: Parameters<typeof api.updateUser>[1]) => {
    try {
      await api.updateUser(u.id, body)
      load()
    } catch (err) {
      alert(err instanceof Error ? err.message : '操作失败')
    }
  }

  const resetPassword = (u: User) => {
    const pw = prompt(`为 ${u.name} 设置新密码（至少 8 位）：`)
    if (pw) patch(u, { password: pw })
  }

  return (
    <div>
      {isAdmin && (
        <div className="members-toolbar">
          <span className="muted">共 {users.length} 人</span>
          <button className="btn primary small" onClick={() => setAdding((v) => !v)}>
            {adding ? '取消' : '＋ 添加成员'}
          </button>
        </div>
      )}
      {adding && (
        <form className="form inline-form" onSubmit={create}>
          <input placeholder="邮箱" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <input placeholder="姓名" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input placeholder="初始密码（≥8 位）" type="password" minLength={8} required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
            <option value="member">成员</option>
            <option value="admin">管理员</option>
          </select>
          <button className="btn primary small">创建</button>
          {error && <div className="form-error">{error}</div>}
        </form>
      )}
      <div className="list members">
        {users.map((u) => (
          <div key={u.id} className={`list-row ${u.is_active ? '' : 'inactive'}`}>
            <span className="avatar" style={{ background: colorFor(u.id) }}>
              {initials(u.name)}
            </span>
            <span className="grow">
              <div>
                {u.name} {u.id === me?.id && <span className="tag">我</span>}
                {!u.is_active && <span className="tag">已停用</span>}
              </div>
              <div className="muted small">
                {u.email} · {u.last_login_at ? `${relativeTime(u.last_login_at)}登录` : '从未登录'}
              </div>
            </span>
            {isAdmin && u.id !== me?.id ? (
              <>
                <select value={u.role} onChange={(e) => patch(u, { role: e.target.value })}>
                  <option value="member">成员</option>
                  <option value="admin">管理员</option>
                </select>
                <button className="btn small" onClick={() => resetPassword(u)}>
                  重置密码
                </button>
                <button className={`btn small ${u.is_active ? 'danger' : ''}`} onClick={() => patch(u, { is_active: !u.is_active })}>
                  {u.is_active ? '停用' : '启用'}
                </button>
              </>
            ) : (
              <span className="muted small">{u.role === 'admin' ? '管理员' : '成员'}</span>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
