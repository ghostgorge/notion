// 后端接口封装。登录令牌保存在 localStorage，同时后端会写入 HttpOnly Cookie（用于图片等直接访问的资源）。

export interface User {
  id: string
  email: string
  name: string
  role: 'admin' | 'member'
  is_active: boolean
  created_at: string
  last_login_at: string | null
}

export interface Page {
  id: string
  parent_id: string | null
  title: string
  icon: string | null
  position: number
  created_by: string | null
  updated_by: string | null
  created_at: string
  updated_at: string
  deleted_at: string | null
  kind: 'doc' | 'database' | 'row'
  is_template: boolean
  share_mode: 'inherit' | 'custom'
  my_level: Level
  is_private: boolean
}

export type Level = 'none' | 'view' | 'comment' | 'edit' | 'full'
export const LEVEL_RANK: Record<Level, number> = { none: 0, view: 1, comment: 2, edit: 3, full: 4 }
export const LEVEL_NAMES: Record<Level, string> = { none: '无权访问', view: '可查看', comment: '可评论', edit: '可编辑', full: '完全控制' }
export const atLeast = (level: Level | undefined, required: Level) => LEVEL_RANK[level ?? 'none'] >= LEVEL_RANK[required]

export interface PageDetail extends Page {
  breadcrumbs: Page[]
  is_favorite: boolean
  properties: Record<string, unknown>
  db_schema: DbSchema | null
}

export interface PermissionEntry {
  subject_type: 'everyone' | 'user' | 'group'
  subject_id: string | null
  level: Exclude<Level, 'none'>
  name?: string
}

export interface Sharing {
  mode: 'inherit' | 'custom'
  entries: PermissionEntry[]
  inherited_from: Page | null
  default_level: Level
  my_level: Level
}

export interface Group {
  id: string
  name: string
  description: string
  member_ids: string[]
}

export interface Comment {
  id: string
  page_id: string
  parent_id: string | null
  user_id: string | null
  body: string
  resolved_at: string | null
  created_at: string
  updated_at: string
}

export interface Notification {
  id: string
  type: 'mention' | 'reply' | 'share' | 'automation' | string
  page_id: string | null
  actor_id: string | null
  body: string
  read_at: string | null
  created_at: string
  page_title: string
}

export interface Version {
  id: string
  page_id: string
  title: string
  kind: 'auto' | 'manual' | 'restore'
  created_by: string | null
  created_at: string
  size: number
}

export type PropType =
  | 'title' | 'text' | 'number' | 'url' | 'checkbox' | 'select' | 'multi_select' | 'date' | 'person'
  | 'relation' | 'rollup' | 'formula' | 'created_time' | 'updated_time' | 'created_by'

export interface SelectOption {
  id: string
  name: string
  color: string
}

export interface Property {
  id: string
  name: string
  type: PropType
  options?: SelectOption[]
  database_id?: string
  relation?: string
  target?: string
  fn?: 'count' | 'sum' | 'avg' | 'min' | 'max' | 'show'
  expression?: string
  format?: 'number' | 'percent' | 'currency'
}

export interface DbSchema {
  properties: Property[]
}

export interface ViewFilter {
  property: string
  op: string
  value?: unknown
}

export interface ViewConfig {
  filters?: ViewFilter[]
  sorts?: { property: string; direction: 'asc' | 'desc' }[]
  group_by?: string
  date_property?: string
  hidden?: string[]
  widths?: Record<string, number>
  cover?: string
}

export interface DbView {
  id: string
  database_id: string
  name: string
  type: 'table' | 'board' | 'calendar' | 'gallery' | 'list'
  config: ViewConfig
  position: number
}

export interface Row {
  id: string
  title: string
  icon: string | null
  properties: Record<string, unknown>
  position: number
  created_at: string
  updated_at: string
  created_by: string | null
  updated_by: string | null
}

export interface RelatedInfo {
  database_id: string
  title: string
  schema: DbSchema | null
  rows: { id: string; title: string; icon: string | null; properties: Record<string, unknown> }[]
  missing?: boolean
}

export interface Database {
  page: Page
  schema: DbSchema
  views: DbView[]
  rows: Row[]
  related: Record<string, RelatedInfo>
  version: string
  my_level: Level
}

export interface BuiltinTemplate {
  key: string
  name: string
  icon: string
  description: string
  kind: 'doc' | 'database'
}

export interface CreatePageBody {
  parent_id?: string | null
  title?: string
  icon?: string | null
  kind?: 'doc' | 'database'
  private?: boolean
  template?: string
}

export interface SearchHit {
  id: string
  title: string
  icon: string | null
  snippet: string
  updated_at: string
}

export interface UploadedFile {
  id: string
  name: string
  mime: string
  size: number
  url: string
}

export interface PublicConfig {
  app_name: string
  ai_enabled: boolean
  max_upload_mb: number
}

const TOKEN_KEY = 'weimian.token'

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  const token = tokenStore.get()
  if (token) headers.Authorization = `Bearer ${token}`
  let payload: BodyInit | undefined
  if (body instanceof FormData) payload = body
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  const resp = await fetch(path, { method, headers, body: payload, credentials: 'same-origin' })
  if (resp.status === 401 && !path.startsWith('/api/auth/login')) onUnauthorized()
  if (!resp.ok) {
    let message = `请求失败（${resp.status}）`
    try {
      const data = await resp.json()
      if (typeof data.detail === 'string') message = data.detail
      else if (Array.isArray(data.detail)) message = '提交的内容不符合要求'
    } catch {
      /* 非 JSON 响应 */
    }
    throw new ApiError(resp.status, message)
  }
  if (resp.status === 204) return undefined as T
  return resp.json() as Promise<T>
}

export const api = {
  config: () => request<PublicConfig>('GET', '/api/config'),

  login: (email: string, password: string) =>
    request<{ token: string; user: User }>('POST', '/api/auth/login', { email, password }),
  logout: () => request<void>('POST', '/api/auth/logout'),
  me: () => request<User>('GET', '/api/auth/me'),
  updateMe: (body: { name?: string; old_password?: string; new_password?: string }) =>
    request<User>('PATCH', '/api/auth/me', body),

  users: () => request<User[]>('GET', '/api/users'),
  createUser: (body: { email: string; name: string; password: string; role: string }) =>
    request<User>('POST', '/api/users', body),
  updateUser: (id: string, body: Partial<{ name: string; role: string; is_active: boolean; password: string }>) =>
    request<User>('PATCH', `/api/users/${id}`, body),

  pages: () => request<Page[]>('GET', '/api/pages'),
  page: (id: string) => request<PageDetail>('GET', `/api/pages/${id}`),
  createPage: (body: CreatePageBody) => request<Page>('POST', '/api/pages', body),
  updatePage: (id: string, body: { title?: string; icon?: string | null; is_template?: boolean }) =>
    request<Page>('PATCH', `/api/pages/${id}`, body),
  movePage: (id: string, body: { parent_id: string | null; before_id?: string | null }) =>
    request<Page>('POST', `/api/pages/${id}/move`, body),
  trashPage: (id: string) => request<void>('DELETE', `/api/pages/${id}`),
  trash: () => request<Page[]>('GET', '/api/trash'),
  restorePage: (id: string) => request<Page>('POST', `/api/pages/${id}/restore`),
  purgePage: (id: string) => request<void>('DELETE', `/api/pages/${id}/permanent`),

  favorites: () => request<Page[]>('GET', '/api/favorites'),
  favorite: (id: string, on: boolean) => request<void>(on ? 'PUT' : 'DELETE', `/api/pages/${id}/favorite`),

  search: (q: string) => request<SearchHit[]>('GET', `/api/search?q=${encodeURIComponent(q)}`),

  upload: (file: File, pageId?: string) => {
    const form = new FormData()
    form.append('file', file)
    if (pageId) form.append('page_id', pageId)
    return request<UploadedFile>('POST', '/api/files', form)
  },

  sharing: (id: string) => request<Sharing>('GET', `/api/pages/${id}/sharing`),
  setSharing: (id: string, body: { mode: 'inherit' | 'custom'; entries: PermissionEntry[] }) =>
    request<Sharing>('PUT', `/api/pages/${id}/sharing`, body),

  groups: () => request<Group[]>('GET', '/api/groups'),
  createGroup: (body: { name: string; description: string; member_ids: string[] }) => request<Group>('POST', '/api/groups', body),
  updateGroup: (id: string, body: { name: string; description: string; member_ids: string[] }) =>
    request<Group>('PUT', `/api/groups/${id}`, body),
  deleteGroup: (id: string) => request<void>('DELETE', `/api/groups/${id}`),

  comments: (pageId: string) => request<Comment[]>('GET', `/api/pages/${pageId}/comments`),
  addComment: (pageId: string, body: { body: string; parent_id?: string | null; mentions?: string[] }) =>
    request<Comment>('POST', `/api/pages/${pageId}/comments`, body),
  updateComment: (id: string, body: { body?: string; resolved?: boolean }) => request<Comment>('PATCH', `/api/comments/${id}`, body),
  deleteComment: (id: string) => request<void>('DELETE', `/api/comments/${id}`),

  notifications: () => request<Notification[]>('GET', '/api/notifications'),
  unreadCount: () => request<{ count: number }>('GET', '/api/notifications/unread-count'),
  markRead: (ids?: string[]) => request<void>('POST', '/api/notifications/read', { ids: ids ?? null }),

  versions: (pageId: string) => request<Version[]>('GET', `/api/pages/${pageId}/versions`),
  version: (id: string) => request<Version & { html: string }>('GET', `/api/versions/${id}`),
  saveVersion: (pageId: string) => request<Version>('POST', `/api/pages/${pageId}/versions`),
  restoreVersion: (id: string) => request<Version>('POST', `/api/versions/${id}/restore`),

  templates: () => request<{ builtin: BuiltinTemplate[]; custom: Page[] }>('GET', '/api/templates'),
  importFile: (file: File, parentId?: string | null, isPrivate = false) => {
    const form = new FormData()
    form.append('file', file)
    if (parentId) form.append('parent_id', parentId)
    form.append('private', String(isPrivate))
    return request<Page>('POST', '/api/import', form)
  },

  database: (id: string) => request<Database>('GET', `/api/databases/${id}`),
  databaseVersion: (id: string) => request<{ version: string }>('GET', `/api/databases/${id}/version`),
  putSchema: (id: string, properties: Property[]) =>
    request<{ schema: DbSchema; version: string }>('PUT', `/api/databases/${id}/schema`, { properties }),
  createView: (id: string, body: Partial<Pick<DbView, 'name' | 'type' | 'config'>>) => request<DbView>('POST', `/api/databases/${id}/views`, body),
  updateView: (id: string, body: Partial<Pick<DbView, 'name' | 'type' | 'config' | 'position'>>) =>
    request<DbView>('PATCH', `/api/views/${id}`, body),
  deleteView: (id: string) => request<void>('DELETE', `/api/views/${id}`),
  createRow: (dbId: string, body: { title?: string; properties?: Record<string, unknown>; before_id?: string | null }) =>
    request<Row>('POST', `/api/databases/${dbId}/rows`, body),
  updateRow: (id: string, body: { title?: string; icon?: string | null; properties?: Record<string, unknown>; before_id?: string | null; to_end?: boolean }) =>
    request<Row>('PATCH', `/api/rows/${id}`, body),
  deleteRow: (id: string) => request<void>('DELETE', `/api/rows/${id}`),
  duplicateRow: (id: string) => request<Row>('POST', `/api/rows/${id}/duplicate`),

  summarize: (pageId: string) => request<{ content: string }>('POST', `/api/ai/pages/${pageId}/summarize`),
}

export function collabUrl(): string {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${location.host}/collab`
}

/** 触发浏览器下载（带登录 Cookie 的 GET 地址）。 */
export function download(url: string) {
  const a = document.createElement('a')
  a.href = url
  a.rel = 'noopener'
  document.body.appendChild(a)
  a.click()
  a.remove()
}
