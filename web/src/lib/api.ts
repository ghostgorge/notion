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
}

export interface PageDetail extends Page {
  breadcrumbs: Page[]
  is_favorite: boolean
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
  createPage: (body: { parent_id?: string | null; title?: string }) => request<Page>('POST', '/api/pages', body),
  updatePage: (id: string, body: { title?: string; icon?: string | null }) =>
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

  summarize: (pageId: string) => request<{ content: string }>('POST', `/api/ai/pages/${pageId}/summarize`),
}

export function collabUrl(): string {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${location.host}/collab`
}
