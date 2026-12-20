// 后端接口封装。登录令牌保存在 localStorage，同时后端会写入 HttpOnly Cookie（用于图片等直接访问的资源）。

export interface User {
  id: string
  email: string
  name: string
  role: 'admin' | 'member'
  is_active: boolean
  created_at: string
  last_login_at: string | null
  auth_source?: 'local' | 'ldap' | 'oidc'
  mfa_enabled?: boolean
}

export interface Me extends User {
  mfa_setup_required?: boolean
  password_expired?: boolean
  token?: string | null
}

export interface LoginResult {
  token: string | null
  user: User | null
  mfa_required: boolean
}

export interface OrgConfig {
  watermark_enabled: boolean
  watermark_text: string
  share_enabled: boolean
  share_max_days: number
  share_require_password: boolean
  mfa_required: 'none' | 'admins' | 'all'
}

export interface OrgSettings extends OrgConfig {
  password_policy: string
}

export interface LicenseStatus {
  licensed: boolean
  expired?: boolean
  error?: string
  enforce: boolean
  active_users: number
  seat_limit: number | null
  edition_name: string
  customer?: string
  edition?: string
  seats?: number
  issued_at?: string
  expires_at?: string | null
  days_left?: number
  license_id?: string
}

export interface AdminOverview {
  users: { total: number; active: number; admins: number; seen_7d: number; mfa_enabled: number; locked: number }
  content: { pages: number; docs: number; databases: number; created_7d: number; edited_7d: number }
  files: { count: number; bytes: number }
  jobs: { queued: number; running: number; failed: number }
  shares: { active: number }
  activity: { day: string; users: number }[]
  license: LicenseStatus
  version: string
}

export interface ShareLink {
  id: string
  page_id: string
  token: string
  url: string
  created_at: string
  expires_at: string | null
  has_password: boolean
  include_children: boolean
  allow_download: boolean
  view_count: number
  last_viewed_at: string | null
  active: boolean
}

export interface PublicShare {
  app_name: string
  expires_at: string | null
  locked: boolean
  id?: string
  root_id?: string
  title?: string
  icon?: string | null
  updated_at?: string
  html?: string
  children?: { id: string; title: string; icon: string | null }[]
  breadcrumb?: { id: string; title: string }[]
  attachments?: { id: string; name: string; size: number; url: string }[]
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
  file_id?: string | null
  file_name?: string | null
  match?: 'keyword' | 'semantic' | 'both' | 'tag'
}

export interface PageRef {
  id: string
  title: string
  icon: string | null
  kind: 'doc' | 'database' | 'row'
  snippet: string
  updated_at: string
}

export interface GraphNode {
  id: string
  title: string
  icon: string | null
  kind: 'doc' | 'database' | 'row' | 'tag'
  degree: number
  tags?: string[]
}

export interface GraphData {
  nodes: GraphNode[]
  edges: { source: string; target: string; kind: 'link' | 'tag' }[]
  truncated?: boolean
}

export interface TagCount {
  name: string
  count: number
}

/** 编辑器 JSON 节点（与后端 content.py 的结构一致） */
export interface DocNode {
  type: string
  attrs?: Record<string, unknown>
  content?: DocNode[]
  text?: string
  marks?: { type: string; attrs?: Record<string, unknown> }[]
}

export interface UploadedFile {
  id: string
  name: string
  mime: string
  size: number
  url: string
  page_id: string | null
  created_at: string
  status: 'pending' | 'processing' | 'done' | 'failed' | 'skipped'
  text_source: 'text' | 'pdf' | 'office' | 'ocr' | 'asr' | null
  error: string | null
  meta: { kind?: string; pages?: number; slides?: number; width?: number; height?: number; duration?: number }
  thumbnail_url: string | null
  text_length: number
  uploaded_by: string | null
}

export interface PublicConfig {
  app_name: string
  ai_enabled: boolean
  max_upload_mb: number
  ldap_enabled?: boolean
  oidc_enabled?: boolean
  oidc_button_text?: string
  asr_enabled?: boolean
  ocr_enabled?: boolean
  semantic_search?: boolean
  version?: string
  password_policy?: string
}

export interface ApiToken {
  id: string
  name: string
  prefix: string
  scope: 'read' | 'write'
  created_at: string
  last_used_at: string | null
  expires_at: string | null
  token?: string
}

export interface Webhook {
  id: string
  name: string
  url: string
  events: string[]
  root_page_id: string | null
  enabled: boolean
  created_at: string
  secret: string
}

export interface WebhookDelivery {
  id: string
  event: string
  status: 'pending' | 'success' | 'failed'
  attempts: number
  response_status: number | null
  response_body: string | null
  created_at: string
  delivered_at: string | null
  payload: Record<string, unknown>
}

export interface AuditEntry {
  id: string
  at: string
  user_id: string | null
  user_email: string
  action: string
  target_type: string | null
  target_id: string | null
  target_title: string
  ip: string
  user_agent: string
  detail: Record<string, unknown>
}

export interface AutomationCondition {
  property: string
  op: string
  value?: unknown
}

export interface AutomationAction {
  type: 'set_property' | 'notify' | 'webhook'
  property?: string
  value?: unknown
  users?: string[]
  person_property?: string
  message?: string
  url?: string
}

export interface Automation {
  id: string
  database_id: string
  name: string
  enabled: boolean
  trigger: { type: 'row_created' | 'property_changed'; property?: string; to?: unknown }
  conditions: AutomationCondition[]
  actions: AutomationAction[]
  run_count: number
  last_run_at: string | null
  last_error: string | null
  created_at: string
}

export type AutomationBody = Pick<Automation, 'name' | 'enabled' | 'trigger' | 'conditions' | 'actions'>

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
  if (resp.status === 401 && !path.startsWith('/api/auth/login') && !path.startsWith('/api/public/')) onUnauthorized()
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

  login: (email: string, password: string, otp?: string) =>
    request<LoginResult>('POST', '/api/auth/login', { email, password, ...(otp ? { otp } : {}) }),
  logout: () => request<void>('POST', '/api/auth/logout'),
  logoutAll: () => request<void>('POST', '/api/auth/logout-all'),
  me: () => request<Me>('GET', '/api/auth/me'),
  updateMe: (body: { name?: string; old_password?: string; new_password?: string }) =>
    request<Me>('PATCH', '/api/auth/me', body),
  mfaSetup: () => request<{ secret: string; otpauth_uri: string; qr: string }>('POST', '/api/auth/2fa/setup'),
  mfaEnable: (code: string) => request<{ recovery_codes: string[] }>('POST', '/api/auth/2fa/enable', { code }),
  mfaDisable: (password: string, code: string) => request<void>('POST', '/api/auth/2fa/disable', { password, code }),
  org: () => request<OrgConfig>('GET', '/api/org'),

  adminOverview: () => request<AdminOverview>('GET', '/api/admin/overview'),
  orgSettings: () => request<OrgSettings>('GET', '/api/admin/settings'),
  saveOrgSettings: (body: Partial<OrgConfig>) => request<OrgSettings>('PUT', '/api/admin/settings', body),
  license: () => request<LicenseStatus>('GET', '/api/admin/license'),
  setLicense: (license: string) => request<LicenseStatus>('PUT', '/api/admin/license', { license }),
  revokeSessions: (userId: string) => request<void>('POST', `/api/users/${userId}/revoke-sessions`),
  resetMfa: (userId: string) => request<void>('POST', `/api/users/${userId}/reset-2fa`),
  unlockUser: (userId: string) => request<void>('POST', `/api/users/${userId}/unlock`),

  shares: (pageId: string) => request<ShareLink[]>('GET', `/api/pages/${pageId}/shares`),
  createShare: (pageId: string, body: { expires_days?: number | null; password?: string; include_children: boolean; allow_download: boolean }) =>
    request<ShareLink>('POST', `/api/pages/${pageId}/shares`, body),
  revokeShare: (id: string) => request<void>('DELETE', `/api/shares/${id}`),
  allShares: () => request<ShareLink[]>('GET', '/api/shares'),
  publicShare: (token: string, page?: string | null) =>
    request<PublicShare>('GET', `/api/public/share/${encodeURIComponent(token)}${page ? `?page=${encodeURIComponent(page)}` : ''}`),
  unlockShare: (token: string, password: string) =>
    request<{ ok: boolean }>('POST', `/api/public/share/${encodeURIComponent(token)}/unlock`, { password }),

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

  pageFiles: (pageId: string) => request<UploadedFile[]>('GET', `/api/files/page/${pageId}`),
  fileInfo: (id: string) => request<UploadedFile>('GET', `/api/files/${id}/info`),
  fileText: (id: string) => request<{ id: string; name: string; status: string; text_source: string | null; text: string }>('GET', `/api/files/${id}/text`),
  reprocessFile: (id: string) => request<UploadedFile>('POST', `/api/files/${id}/reprocess`),
  appendContent: (pageId: string, content: string, format: 'markdown' | 'text' = 'markdown') =>
    request<{ content: string }>('POST', `/api/pages/${pageId}/content`, { content, format, mode: 'append' }),

  automations: (dbId: string) => request<Automation[]>('GET', `/api/databases/${dbId}/automations`),
  createAutomation: (dbId: string, body: AutomationBody) => request<Automation>('POST', `/api/databases/${dbId}/automations`, body),
  updateAutomation: (id: string, body: AutomationBody) => request<Automation>('PUT', `/api/automations/${id}`, body),
  deleteAutomation: (id: string) => request<void>('DELETE', `/api/automations/${id}`),

  tokens: () => request<ApiToken[]>('GET', '/api/tokens'),
  createToken: (body: { name: string; scope: 'read' | 'write'; expires_days?: number | null }) => request<ApiToken>('POST', '/api/tokens', body),
  revokeToken: (id: string) => request<void>('DELETE', `/api/tokens/${id}`),

  webhookEvents: () => request<string[]>('GET', '/api/webhooks/events'),
  webhooks: () => request<Webhook[]>('GET', '/api/webhooks'),
  createWebhook: (body: Pick<Webhook, 'name' | 'url' | 'events' | 'root_page_id' | 'enabled'>) => request<Webhook>('POST', '/api/webhooks', body),
  updateWebhook: (id: string, body: Pick<Webhook, 'name' | 'url' | 'events' | 'root_page_id' | 'enabled'>) =>
    request<Webhook>('PUT', `/api/webhooks/${id}`, body),
  deleteWebhook: (id: string) => request<void>('DELETE', `/api/webhooks/${id}`),
  rotateWebhookSecret: (id: string) => request<Webhook>('POST', `/api/webhooks/${id}/rotate-secret`),
  testWebhook: (id: string) => request<WebhookDelivery>('POST', `/api/webhooks/${id}/test`),
  deliveries: (id: string) => request<WebhookDelivery[]>('GET', `/api/webhooks/${id}/deliveries`),
  redeliver: (id: string) => request<WebhookDelivery>('POST', `/api/webhooks/deliveries/${id}/redeliver`),

  auditLogs: (params: Record<string, string | number | undefined>) => {
    const q = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '') q.set(k, String(v))
    return request<{ total: number; items: AuditEntry[] }>('GET', `/api/audit-logs?${q}`)
  },
  auditActions: () => request<string[]>('GET', '/api/audit-logs/actions'),

  backlinks: (pageId: string) => request<{ links: PageRef[]; mentions: PageRef[] }>('GET', `/api/pages/${pageId}/backlinks`),
  graph: (opts: { pageId?: string; depth?: number; tags?: boolean; orphans?: boolean } = {}) => {
    const q = new URLSearchParams()
    if (opts.pageId) q.set('page_id', opts.pageId)
    if (opts.depth) q.set('depth', String(opts.depth))
    if (opts.tags) q.set('tags', 'true')
    if (opts.orphans === false) q.set('orphans', 'false')
    return request<GraphData>('GET', `/api/graph?${q}`)
  },
  tags: () => request<TagCount[]>('GET', '/api/tags'),
  tagPages: (name: string) => request<PageRef[]>('GET', `/api/tags/${name.split('/').map(encodeURIComponent).join('/')}`),
  suggestLinks: (q: string) => request<PageRef[]>('GET', `/api/links/suggest?q=${encodeURIComponent(q)}`),
  resolveLinks: (ids: string[]) =>
    request<Record<string, { title: string; icon: string | null; kind: string }>>('POST', '/api/links/resolve', { ids }),
  convertMarkdown: (markdown: string) => request<{ nodes: DocNode[] }>('POST', '/api/markdown/convert', { markdown }),
  dailyNote: (date?: string) => request<Page>('POST', '/api/daily', date ? { date } : {}),
  pageContent: (pageId: string, format: 'markdown' | 'html' | 'text' = 'markdown') =>
    request<{ content: string }>('GET', `/api/pages/${pageId}/content?format=${format}`),
  replaceContent: (pageId: string, content: string) =>
    request<{ content: string }>('POST', `/api/pages/${pageId}/content`, { content, format: 'markdown', mode: 'replace' }),
  importVault: (file: File, parentId?: string | null, isPrivate = false) => {
    const form = new FormData()
    form.append('file', file)
    if (parentId) form.append('parent_id', parentId)
    form.append('private', String(isPrivate))
    return request<Page>('POST', '/api/import/vault', form)
  },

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
