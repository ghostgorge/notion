import { useEffect, useState, type FormEvent } from 'react'
import { api, type Group, type User } from '../lib/api'
import { useAuth } from '../lib/auth'
import { colorFor, initials, relativeTime } from '../lib/util'
import Modal from './Modal'
import { AuditTab, TokensTab, WebhooksTab } from './AdminTabs'
import { ComplianceTab, LicenseTab, OverviewTab } from './AdminConsole'
import { MfaSection, PasswordForm, SessionsSection } from './Security'

type Tab = 'account' | 'security' | 'members' | 'groups' | 'tokens' | 'overview' | 'compliance' | 'license' | 'webhooks' | 'audit'

export default function SettingsDialog({ onClose, initialTab = 'account' }: { onClose: () => void; initialTab?: Tab }) {
  const { user } = useAuth()
  const [tab, setTab] = useState<Tab>(initialTab)
  const isAdmin = user?.role === 'admin'
  return (
    <Modal title="设置" onClose={onClose} width={900}>
      <div className="tabs">
        <button className={tab === 'account' ? 'active' : ''} onClick={() => setTab('account')}>
          我的账号
        </button>
        <button className={tab === 'security' ? 'active' : ''} onClick={() => setTab('security')}>
          登录安全
        </button>
        <button className={tab === 'members' ? 'active' : ''} onClick={() => setTab('members')}>
          成员{user?.role === 'admin' ? '管理' : ''}
        </button>
        <button className={tab === 'groups' ? 'active' : ''} onClick={() => setTab('groups')}>
          团队
        </button>
        <button className={tab === 'tokens' ? 'active' : ''} onClick={() => setTab('tokens')}>
          API 令牌
        </button>
        {isAdmin && (
          <>
            <span className="tabs-sep" />
            <button className={tab === 'overview' ? 'active' : ''} onClick={() => setTab('overview')}>
              概览
            </button>
            <button className={tab === 'compliance' ? 'active' : ''} onClick={() => setTab('compliance')}>
              安全与合规
            </button>
            <button className={tab === 'license' ? 'active' : ''} onClick={() => setTab('license')}>
              授权
            </button>
            <button className={tab === 'webhooks' ? 'active' : ''} onClick={() => setTab('webhooks')}>
              Webhook
            </button>
            <button className={tab === 'audit' ? 'active' : ''} onClick={() => setTab('audit')}>
              审计日志
            </button>
          </>
        )}
      </div>
      {tab === 'account' && <AccountTab />}
      {tab === 'security' && <SecurityTab />}
      {tab === 'overview' && <OverviewTab />}
      {tab === 'compliance' && <ComplianceTab />}
      {tab === 'license' && <LicenseTab />}
      {tab === 'members' && <MembersTab />}
      {tab === 'groups' && <GroupsTab />}
      {tab === 'tokens' && <TokensTab />}
      {tab === 'webhooks' && <WebhooksTab />}
      {tab === 'audit' && <AuditTab />}
    </Modal>
  )
}

function SecurityTab() {
  const { user } = useAuth()
  const local = !user!.auth_source || user!.auth_source === 'local'
  return (
    <div className="security-tab">
      <h3 className="panel-title">双因素认证</h3>
      <MfaSection />
      <h3 className="panel-title">修改密码</h3>
      {local ? (
        <PasswordForm />
      ) : (
        <p className="muted small">
          你使用{user!.auth_source === 'ldap' ? '企业域账号（LDAP）' : '统一身份认证（单点登录）'}登录，密码请在企业身份系统中修改。
        </p>
      )}
      <h3 className="panel-title">登录设备</h3>
      <SessionsSection />
    </div>
  )
}

function AccountTab() {
  const { user, setUser } = useAuth()
  const [name, setName] = useState(user!.name)
  const [msg, setMsg] = useState('')

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setMsg('')
    try {
      const updated = await api.updateMe({ name })
      setUser(updated)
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
      <p className="muted small">
        修改密码、双因素认证、退出所有设备请到「登录安全」。
      </p>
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

  const { config } = useAuth()
  const resetPassword = (u: User) => {
    const pw = prompt(`为 ${u.name} 设置新密码（${config?.password_policy ?? '至少 8 位'}）：`)
    if (pw) patch(u, { password: pw })
  }

  const more = async (u: User, action: string) => {
    const ops: Record<string, [string, () => Promise<void>]> = {
      revoke: [`让 ${u.name} 在所有设备上立即下线？`, () => api.revokeSessions(u.id)],
      mfa: [`关闭 ${u.name} 的双因素认证？（用于手机丢失等情况，对方下次登录只需密码）`, () => api.resetMfa(u.id)],
      unlock: [`解除 ${u.name} 因多次输错密码导致的登录锁定？`, () => api.unlockUser(u.id)],
    }
    const op = ops[action]
    if (!op || !confirm(op[0])) return
    try {
      await op[1]()
      load()
    } catch (err) {
      alert(err instanceof Error ? err.message : '操作失败')
    }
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
          <input placeholder="初始密码" title={config?.password_policy} type="password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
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
                {u.mfa_enabled && <span className="tag ok" title="已启用双因素认证">双因素</span>}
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
                <select className="more-actions" value="" aria-label="更多操作" onChange={(e) => more(u, e.target.value)}>
                  <option value="">更多…</option>
                  <option value="revoke">强制下线</option>
                  {u.mfa_enabled && <option value="mfa">重置双因素认证</option>}
                  <option value="unlock">解除登录锁定</option>
                </select>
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

function GroupsTab() {
  const { user: me } = useAuth()
  const isAdmin = me?.role === 'admin'
  const [groups, setGroups] = useState<Group[]>([])
  const [users, setUsers] = useState<User[]>([])
  const [edit, setEdit] = useState<{ id?: string; name: string; description: string; member_ids: string[] } | null>(null)
  const [error, setError] = useState('')

  const load = () => api.groups().then(setGroups)
  useEffect(() => {
    load()
    api.users().then(setUsers)
  }, [])

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!edit) return
    setError('')
    try {
      const body = { name: edit.name, description: edit.description, member_ids: edit.member_ids }
      if (edit.id) await api.updateGroup(edit.id, body)
      else await api.createGroup(body)
      setEdit(null)
      load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    }
  }

  const remove = async (g: Group) => {
    if (!confirm(`删除团队「${g.name}」？授予该团队的页面权限也会一并移除。`)) return
    await api.deleteGroup(g.id)
    load()
  }

  const name = (id: string) => users.find((u) => u.id === id)?.name ?? '（已删除）'

  return (
    <div>
      <div className="members-toolbar">
        <span className="muted">团队用于批量授予页面权限{isAdmin ? '' : '（由管理员维护）'}</span>
        {isAdmin && !edit && (
          <button className="btn primary small" onClick={() => setEdit({ name: '', description: '', member_ids: [] })}>
            ＋ 新建团队
          </button>
        )}
      </div>
      {edit && (
        <form className="form group-form" onSubmit={save}>
          <label>
            名称
            <input required maxLength={100} value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
          </label>
          <label>
            说明
            <input maxLength={500} value={edit.description} onChange={(e) => setEdit({ ...edit, description: e.target.value })} />
          </label>
          <div className="group-members">
            {users.filter((u) => u.is_active).map((u) => (
              <label key={u.id} className="prop-toggle">
                <input
                  type="checkbox"
                  checked={edit.member_ids.includes(u.id)}
                  onChange={(e) =>
                    setEdit({ ...edit, member_ids: e.target.checked ? [...edit.member_ids, u.id] : edit.member_ids.filter((x) => x !== u.id) })
                  }
                />
                {u.name} <span className="muted small">{u.email}</span>
              </label>
            ))}
          </div>
          {error && <div className="form-error">{error}</div>}
          <div className="form-actions">
            <button type="button" className="btn" onClick={() => setEdit(null)}>
              取消
            </button>
            <button className="btn primary">保存</button>
          </div>
        </form>
      )}
      <div className="list">
        {groups.length === 0 && <div className="muted empty">还没有团队</div>}
        {groups.map((g) => (
          <div key={g.id} className="list-row">
            <span className="avatar" style={{ background: colorFor(g.id) }}>
              组
            </span>
            <span className="grow">
              <div>
                {g.name} <span className="muted small">{g.member_ids.length} 人</span>
              </div>
              <div className="muted small clamp">{g.description || g.member_ids.map(name).join('、') || '暂无成员'}</div>
            </span>
            {isAdmin && (
              <>
                <button className="btn small" onClick={() => setEdit({ id: g.id, name: g.name, description: g.description, member_ids: g.member_ids })}>
                  编辑
                </button>
                <button className="btn small danger" onClick={() => remove(g)}>
                  删除
                </button>
              </>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
