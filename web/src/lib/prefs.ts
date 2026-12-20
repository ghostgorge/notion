// 阅读与写作偏好（保存在本机浏览器）：主题、正文宽度、字体、字号、专注模式、打字机模式、大纲。
import { createStore, useStore } from './store'

export interface Prefs {
  theme: 'light' | 'dark' | 'auto'
  width: 'normal' | 'wide' | 'full'
  font: 'sans' | 'serif'
  fontSize: number
  focus: boolean
  typewriter: boolean
  outline: boolean
  wordCount: boolean
}

const KEY = 'weimian.prefs'
const DEFAULTS: Prefs = { theme: 'light', width: 'normal', font: 'sans', fontSize: 15, focus: false, typewriter: false, outline: false, wordCount: true }

function load(): Prefs {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) ?? '{}') }
  } catch {
    return DEFAULTS
  }
}

const store = createStore<Prefs>(load())
const media = window.matchMedia?.('(prefers-color-scheme: dark)')

function apply() {
  const p = store.get()
  const root = document.documentElement
  root.dataset.theme = p.theme === 'auto' ? (media?.matches ? 'dark' : 'light') : p.theme
  root.dataset.width = p.width
  root.dataset.font = p.font
  root.style.setProperty('--editor-size', `${p.fontSize}px`)
  root.classList.toggle('focus-mode', p.focus)
}
apply()
media?.addEventListener?.('change', apply)

export const prefsStore = {
  get: store.get,
  subscribe: store.subscribe,
  set(patch: Partial<Prefs>) {
    store.set(patch)
    localStorage.setItem(KEY, JSON.stringify(store.get()))
    apply()
  },
  toggle(key: 'focus' | 'typewriter' | 'outline' | 'wordCount') {
    this.set({ [key]: !store.get()[key] })
  },
}

export const usePrefs = () => useStore(store)
