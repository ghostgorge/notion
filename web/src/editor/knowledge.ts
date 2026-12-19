// 第五阶段的编辑器扩展：
//   页面链接 [[…]]（行内原子节点，始终显示目标页面的最新标题；未创建的页面点击即可创建）
//   #标签（行内原子节点，支持「项目/研发」式的层级标签）
//   数学公式（$行内$ 与 $$块级$$，KaTeX 渲染，点击即可编辑）
//   代码块语言选择与 Mermaid 图表实时预览
//   打字机模式（光标所在行始终保持在屏幕中部）
import { InputRule, mergeAttributes, Node, Extension, type Editor } from '@tiptap/core'
import CodeBlock from '@tiptap/extension-code-block'
import { Plugin, PluginKey, TextSelection } from '@tiptap/pm/state'
import type { Node as PMNode } from '@tiptap/pm/model'
import Suggestion, { type SuggestionProps } from '@tiptap/suggestion'
import katex from 'katex'
import { api } from '../lib/api'
import { navigateTo, refStore } from '../lib/refs'
import { prefsStore } from '../lib/prefs'
import { mathEditor } from './MathEditor'
import { pickerStore, type PickerItem } from './PickerMenu'

const TAG_CHARS = "[^\\s#\\[\\](){}<>（）【】,，.。;；:：!！?？'\"、`$]"
export const TAG_NAME = new RegExp(`^${TAG_CHARS}+$`, 'u')

export function normalizeTag(name: string): string {
  return name.trim().replace(/^#+/, '').toLowerCase().slice(0, 100)
}

/** 新建页面的方式由页面组件提供（需要知道当前页面的位置）；返回新页面 id */
export type CreateLinkedPage = (title: string) => Promise<string | null>

type GetPos = () => number | undefined

function setAttrs(editor: Editor, getPos: GetPos, attrs: Record<string, unknown>) {
  const pos = getPos()
  if (pos === undefined) return
  const node = editor.state.doc.nodeAt(pos)
  if (!node) return
  editor.view.dispatch(editor.state.tr.setNodeMarkup(pos, undefined, { ...node.attrs, ...attrs }))
}

function deleteNode(editor: Editor, getPos: GetPos) {
  const pos = getPos()
  const node = pos === undefined ? null : editor.state.doc.nodeAt(pos)
  if (pos === undefined || !node) return
  editor.view.dispatch(editor.state.tr.delete(pos, pos + node.nodeSize))
}

// ------------------------------------------------------------------ 页面链接

export const PageLink = Node.create<{ createPage?: CreateLinkedPage }>({
  name: 'pageLink',
  group: 'inline',
  inline: true,
  atom: true,
  selectable: true,

  addOptions() {
    return { createPage: undefined }
  },

  addAttributes() {
    return {
      id: {
        default: null,
        parseHTML: (el) => el.getAttribute('data-id'),
        renderHTML: (a) => (a.id ? { 'data-id': a.id } : {}),
      },
      title: {
        default: '',
        parseHTML: (el) => el.getAttribute('data-title') ?? el.textContent ?? '',
        renderHTML: (a) => ({ 'data-title': a.title }),
      },
    }
  },

  parseHTML() {
    return [{ tag: 'span[data-type="pageLink"]' }, { tag: 'a[data-type="pageLink"]' }]
  },

  renderHTML({ node, HTMLAttributes }) {
    return ['span', mergeAttributes(HTMLAttributes, { 'data-type': 'pageLink', class: 'page-link' }), node.attrs.title || '无标题']
  },

  renderText({ node }) {
    return node.attrs.title
  },

  addNodeView() {
    return ({ node, editor, getPos }) => {
      let current = node
      const dom = document.createElement('span')
      dom.className = 'page-link'
      dom.contentEditable = 'false'
      dom.setAttribute('data-type', 'pageLink')
      const icon = document.createElement('span')
      icon.className = 'page-link-icon'
      const text = document.createElement('span')
      text.className = 'page-link-text'
      dom.append(icon, text)

      const paint = () => {
        const id = current.attrs.id as string | null
        const info = id ? refStore.get(id) : undefined
        const title = info?.title || current.attrs.title || '无标题'
        text.textContent = title
        icon.textContent = info?.icon || (info?.kind === 'database' ? '🗃' : '↗')
        dom.classList.toggle('unresolved', !id)
        dom.classList.toggle('broken', !!id && info === null)
        if (id && info) dom.setAttribute('data-preview-id', id)
        else dom.removeAttribute('data-preview-id')
        dom.title = !id ? `页面「${current.attrs.title}」尚未创建，点击创建` : info === null ? '页面不存在或无权访问' : ''
      }
      paint()
      const unsubscribe = refStore.subscribe(paint)

      dom.addEventListener('click', async (e) => {
        e.preventDefault()
        const id = current.attrs.id as string | null
        if (id) {
          if (e.ctrlKey || e.metaKey) window.open(`/p/${id}`, '_blank', 'noopener')
          else navigateTo(`/p/${id}`)
          return
        }
        const create = this.options.createPage
        if (!create || !editor.isEditable) return
        const newId = await create(current.attrs.title || '无标题')
        if (newId) {
          setAttrs(editor, getPos as GetPos, { id: newId })
          navigateTo(`/p/${newId}`)
        }
      })

      return {
        dom,
        update: (n: PMNode) => {
          if (n.type !== current.type) return false
          current = n
          paint()
          return true
        },
        destroy: unsubscribe,
        ignoreMutation: () => true,
      }
    }
  },

  addProseMirrorPlugins() {
    const editor = this.editor
    return [
      Suggestion<PickerItem>({
        editor,
        pluginKey: new PluginKey('pageLinkSuggest'),
        char: '[[',
        allowSpaces: true,
        allowedPrefixes: null,
        items: async ({ query }) => {
          const q = query.replace(/\]+$/, '').trim()
          let refs: Awaited<ReturnType<typeof api.suggestLinks>> = []
          try {
            refs = await api.suggestLinks(q)
          } catch {
            /* 离线时仍可插入未解析的链接 */
          }
          const items: PickerItem[] = refs.map((r) => ({
            key: r.id,
            icon: r.icon || (r.kind === 'database' ? '🗃' : '📄'),
            title: r.title || '无标题',
            hint: r.kind === 'row' ? '数据库记录' : '',
            data: { id: r.id, title: r.title },
          }))
          if (q && !refs.some((r) => r.title.toLowerCase() === q.toLowerCase()))
            items.push({ key: `new:${q}`, icon: '＋', title: `链接到新页面「${q}」`, hint: '点击链接时再创建', data: { id: null, title: q } })
          return items
        },
        command: ({ editor: e, range, props }) => {
          const data = props.data as { id: string | null; title: string }
          e.chain().focus().insertContentAt(range, [{ type: 'pageLink', attrs: data }, { type: 'text', text: ' ' }]).run()
        },
        render: () => pickerRender('链接到页面'),
      }),
    ]
  },
})

// ------------------------------------------------------------------ 标签

export const Tag = Node.create({
  name: 'tag',
  group: 'inline',
  inline: true,
  atom: true,
  selectable: true,

  addAttributes() {
    return {
      name: {
        default: '',
        parseHTML: (el) => normalizeTag(el.getAttribute('data-name') ?? el.textContent ?? ''),
        renderHTML: (a) => ({ 'data-name': a.name }),
      },
    }
  },

  parseHTML() {
    return [{ tag: 'span[data-type="tag"]' }]
  },

  renderHTML({ node, HTMLAttributes }) {
    return ['span', mergeAttributes(HTMLAttributes, { 'data-type': 'tag', class: 'tag-chip' }), `#${node.attrs.name}`]
  },

  renderText({ node }) {
    return `#${node.attrs.name}`
  },

  addNodeView() {
    return ({ node }) => {
      let current = node
      const dom = document.createElement('span')
      dom.className = 'tag-chip'
      dom.contentEditable = 'false'
      dom.setAttribute('data-type', 'tag')
      const paint = () => {
        dom.textContent = `#${current.attrs.name}`
        dom.title = `查看带有 #${current.attrs.name} 的页面`
      }
      paint()
      dom.addEventListener('click', (e) => {
        e.preventDefault()
        navigateTo(`/tags/${current.attrs.name}`)
      })
      return {
        dom,
        update: (n: PMNode) => {
          if (n.type !== current.type) return false
          current = n
          paint()
          return true
        },
        ignoreMutation: () => true,
      }
    }
  },

  addInputRules() {
    // 「#名称」后输入空格即转换为标签；行首的「# 」仍是标题，纯数字（如 #1）不转换
    const find = new RegExp(`(^|[\\s\\u3000，。、；：！？（）])#(${TAG_CHARS}+)\\s$`, 'u')
    return [
      new InputRule({
        find,
        handler: ({ state, range, match }) => {
          const name = normalizeTag(match[2])
          if (!name || /^\d+$/.test(name)) return null
          const start = range.from + match[1].length
          state.tr.replaceWith(start, range.to, [this.type.create({ name }), state.schema.text(' ')])
        },
      }),
    ]
  },

  addProseMirrorPlugins() {
    let tags: string[] | null = null
    let loadedAt = 0
    return [
      Suggestion<PickerItem>({
        editor: this.editor,
        pluginKey: new PluginKey('tagSuggest'),
        char: '#',
        allowedPrefixes: null,
        minQueryLength: 1,
        allow: ({ state, range }) => {
          // 行首的「#」用于标题，不弹出标签提示
          const $from = state.doc.resolve(range.from)
          return $from.parentOffset > 0
        },
        items: async ({ query }) => {
          if (!tags || Date.now() - loadedAt > 30000) {
            try {
              tags = (await api.tags()).map((t) => t.name)
              loadedAt = Date.now()
            } catch {
              tags = []
            }
          }
          const q = normalizeTag(query)
          if (!q || !TAG_NAME.test(q)) return []
          const items: PickerItem[] = tags
            .filter((t) => t.includes(q))
            .sort((a, b) => Number(!b.startsWith(q)) - Number(!a.startsWith(q)) || a.length - b.length)
            .slice(0, 8)
            .map((t) => ({ key: t, icon: '#', title: t, hint: '', data: t }))
          if (!tags.includes(q) && !/^\d+$/.test(q)) items.push({ key: `new:${q}`, icon: '＋', title: `新标签「${q}」`, hint: '', data: q })
          return items
        },
        command: ({ editor, range, props }) => {
          editor.chain().focus().insertContentAt(range, [{ type: 'tag', attrs: { name: props.data } }, { type: 'text', text: ' ' }]).run()
        },
        render: () => pickerRender('标签'),
      }),
    ]
  },
})

// ------------------------------------------------------------------ 数学公式

function renderTex(el: HTMLElement, latex: string, display: boolean) {
  if (!latex.trim()) {
    el.innerHTML = ''
    el.textContent = display ? '点击输入公式（LaTeX）' : '公式'
    el.classList.add('math-empty')
    return
  }
  el.classList.remove('math-empty')
  try {
    el.innerHTML = katex.renderToString(latex, { displayMode: display, throwOnError: false, strict: 'ignore', trust: false })
  } catch {
    el.textContent = latex
  }
}

/** 编辑完公式后把光标放到公式之后（块级公式后面没有段落时补一个），避免继续输入时覆盖选中的公式 */
function caretAfter(editor: Editor, getPos: GetPos) {
  const pos = getPos()
  const node = pos === undefined ? null : editor.state.doc.nodeAt(pos)
  if (pos === undefined || !node) return
  let tr = editor.state.tr
  let after = pos + node.nodeSize
  if (node.isBlock) {
    const next = tr.doc.nodeAt(after)
    if (!next || !next.isTextblock) tr = tr.insert(after, editor.schema.nodes.paragraph.create())
    after += 1
  }
  editor.view.dispatch(tr.setSelection(TextSelection.create(tr.doc, after)).scrollIntoView())
}

/** 下一次创建的空公式自动打开编辑框（只对本地插入生效，协作者插入的不弹出） */
let autoOpenMath = false
export function expectNewMath() {
  autoOpenMath = true
}

function mathNodeView(display: boolean) {
  return ({ node, editor, getPos }: { node: PMNode; editor: Editor; getPos: GetPos | boolean }) => {
    let current = node
    const dom = document.createElement(display ? 'div' : 'span')
    dom.className = display ? 'math-block' : 'math-inline'
    dom.contentEditable = 'false'
    renderTex(dom, current.attrs.latex, display)

    const open = () => {
      if (!editor.isEditable) return
      const rect = dom.getBoundingClientRect()
      mathEditor.open({
        latex: current.attrs.latex,
        display,
        rect,
        save: (latex) => {
          if (!latex.trim() && !display) deleteNode(editor, getPos as GetPos)
          else {
            setAttrs(editor, getPos as GetPos, { latex })
            caretAfter(editor, getPos as GetPos)
          }
          editor.view.focus()
        },
        remove: () => {
          deleteNode(editor, getPos as GetPos)
          editor.commands.focus()
        },
      })
    }
    dom.addEventListener('click', (e) => {
      e.preventDefault()
      open()
    })
    if (autoOpenMath && !current.attrs.latex) {
      autoOpenMath = false
      requestAnimationFrame(open)
    }
    return {
      dom,
      update: (n: PMNode) => {
        if (n.type !== current.type) return false
        if (n.attrs.latex !== current.attrs.latex) renderTex(dom, n.attrs.latex, display)
        current = n
        return true
      },
      ignoreMutation: () => true,
      stopEvent: (e: Event) => e.type === 'click',
    }
  }
}

const latexAttr = {
  latex: {
    default: '',
    parseHTML: (el: HTMLElement) => el.getAttribute('data-latex') ?? el.textContent ?? '',
    renderHTML: (a: Record<string, unknown>) => ({ 'data-latex': a.latex }),
  },
}

export const MathInline = Node.create({
  name: 'mathInline',
  group: 'inline',
  inline: true,
  atom: true,
  selectable: true,
  addAttributes: () => latexAttr,
  parseHTML: () => [{ tag: 'span[data-type="mathInline"]' }],
  renderHTML({ node, HTMLAttributes }) {
    return ['span', mergeAttributes(HTMLAttributes, { 'data-type': 'mathInline', class: 'math-inline' }), node.attrs.latex]
  },
  renderText: ({ node }) => `$${node.attrs.latex}$`,
  addNodeView() {
    return mathNodeView(false)
  },
  addInputRules() {
    // 输入 $公式$ 的结尾「$」时转换；首尾不能是空格（避免把「$5 和 $6」当成公式）
    return [
      new InputRule({
        find: /(^|[^$\\\w])\$([^$\s](?:[^$]*?[^$\s\\])?)\$$/,
        handler: ({ state, range, match }) => {
          const start = range.from + match[1].length
          state.tr.replaceWith(start, range.to, this.type.create({ latex: match[2] }))
        },
      }),
    ]
  },
})

export const MathBlock = Node.create({
  name: 'mathBlock',
  group: 'block',
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes: () => latexAttr,
  parseHTML: () => [{ tag: 'div[data-type="mathBlock"]' }],
  renderHTML({ node, HTMLAttributes }) {
    return ['div', mergeAttributes(HTMLAttributes, { 'data-type': 'mathBlock', class: 'math-block' }), node.attrs.latex]
  },
  renderText: ({ node }) => `$$\n${node.attrs.latex}\n$$`,
  addNodeView() {
    return mathNodeView(true)
  },
  addInputRules() {
    // 空行输入「$$」再按空格或回车，插入公式块
    return [
      new InputRule({
        find: /^\$\$\s$/,
        handler: ({ range, chain }) => {
          expectNewMath()
          chain().deleteRange(range).insertContent({ type: 'mathBlock', attrs: { latex: '' } }).run()
        },
      }),
    ]
  },
  addKeyboardShortcuts() {
    return {
      Enter: ({ editor }) => {
        const { $from, empty } = editor.state.selection
        if (!empty || $from.parent.type.name !== 'paragraph' || $from.parent.textContent !== '$$') return false
        expectNewMath()
        const start = $from.start()
        return editor.chain().deleteRange({ from: start, to: $from.end() }).insertContent({ type: 'mathBlock', attrs: { latex: '' } }).run()
      },
    }
  },
})

// ------------------------------------------------------------------ 代码块：语言选择与 Mermaid 预览

export const CODE_LANGUAGES = ['', 'mermaid', 'python', 'javascript', 'typescript', 'java', 'go', 'c', 'cpp', 'csharp', 'sql', 'bash', 'json', 'yaml', 'xml', 'html', 'css', 'markdown']

let mermaidSeq = 0
let mermaidLoader: Promise<typeof import('mermaid').default> | null = null
let mermaidTheme = ''
async function loadMermaid() {
  mermaidLoader ??= import('mermaid').then((m) => m.default)
  const mermaid = await mermaidLoader
  const theme = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'default'
  if (theme !== mermaidTheme) {
    mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme })
    mermaidTheme = theme
  }
  return mermaid
}

export const CodeBlockPlus = CodeBlock.extend({
  addNodeView() {
    return ({ node, editor, getPos }) => {
      let current = node
      const dom = document.createElement('div')
      dom.className = 'code-block'
      const head = document.createElement('div')
      head.className = 'code-block-head'
      head.contentEditable = 'false'
      const select = document.createElement('select')
      select.title = '代码语言'
      for (const lang of CODE_LANGUAGES) {
        const opt = document.createElement('option')
        opt.value = lang
        opt.textContent = lang === '' ? '纯文本' : lang === 'mermaid' ? 'Mermaid 图表' : lang
        select.appendChild(opt)
      }
      select.addEventListener('change', () => setAttrs(editor, getPos as GetPos, { language: select.value || null }))
      head.appendChild(select)
      const pre = document.createElement('pre')
      const code = document.createElement('code')
      pre.appendChild(code)
      const preview = document.createElement('div')
      preview.className = 'mermaid-preview'
      preview.contentEditable = 'false'
      dom.append(head, pre, preview)

      let timer: number | undefined
      let lastSource = ''
      const draw = async () => {
        const source = current.textContent
        if (source === lastSource) return
        lastSource = source
        if (!source.trim()) {
          preview.innerHTML = '<div class="muted small">在上方输入 Mermaid 语法，这里显示图表</div>'
          return
        }
        try {
          const mermaid = await loadMermaid()
          const { svg } = await mermaid.render(`wm-mermaid-${++mermaidSeq}`, source)
          if (current.textContent === source) preview.innerHTML = svg
        } catch (err) {
          preview.innerHTML = ''
          const msg = document.createElement('div')
          msg.className = 'mermaid-error'
          msg.textContent = `图表语法有误：${err instanceof Error ? err.message.split('\n')[0] : String(err)}`
          preview.appendChild(msg)
        }
      }
      const paint = () => {
        const lang = (current.attrs.language as string | null) ?? ''
        select.value = CODE_LANGUAGES.includes(lang) ? lang : ''
        if (!CODE_LANGUAGES.includes(lang) && lang) {
          const opt = document.createElement('option')
          opt.value = opt.textContent = lang
          select.appendChild(opt)
          select.value = lang
        }
        select.disabled = !editor.isEditable
        code.className = lang ? `language-${lang}` : ''
        const isMermaid = lang === 'mermaid'
        dom.classList.toggle('is-mermaid', isMermaid)
        preview.hidden = !isMermaid
        if (isMermaid) {
          window.clearTimeout(timer)
          timer = window.setTimeout(draw, lastSource ? 500 : 0)
        } else lastSource = ''
      }
      paint()
      return {
        dom,
        contentDOM: code,
        update: (n: PMNode) => {
          if (n.type !== current.type) return false
          current = n
          paint()
          return true
        },
        ignoreMutation: (m) => head.contains(m.target as globalThis.Node) || preview.contains(m.target as globalThis.Node),
        stopEvent: (e) => head.contains(e.target as globalThis.Node) || preview.contains(e.target as globalThis.Node),
        destroy: () => window.clearTimeout(timer),
      }
    }
  },
})

// ------------------------------------------------------------------ 打字机模式

export const Typewriter = Extension.create({
  name: 'typewriter',
  addProseMirrorPlugins() {
    let pointer = 0
    return [
      new Plugin({
        key: new PluginKey('typewriter'),
        props: {
          handleDOMEvents: {
            mousedown: () => {
              pointer = Date.now()
              return false
            },
          },
        },
        view: () => ({
          update: (view, prev) => {
            if (!prefsStore.get().typewriter || !view.hasFocus()) return
            if (prev.doc.eq(view.state.doc) && prev.selection.eq(view.state.selection)) return
            if (Date.now() - pointer < 400) return // 鼠标点击定位时不滚动
            const scroller = view.dom.closest('.main') as HTMLElement | null
            if (!scroller) return
            const coords = view.coordsAtPos(view.state.selection.head)
            const box = scroller.getBoundingClientRect()
            const target = box.top + box.height * 0.45
            const delta = coords.top - target
            if (Math.abs(delta) > 8) scroller.scrollBy({ top: delta, behavior: 'smooth' })
          },
        }),
      }),
    ]
  },
})

// ------------------------------------------------------------------ 候选菜单（[[ 链接与 # 标签共用）

function pickerRender(title: string) {
  let current: SuggestionProps<PickerItem> | null = null
  const sync = (props: SuggestionProps<PickerItem>) => {
    current = props
    const s = pickerStore.get()
    pickerStore.set({
      open: true,
      title,
      items: props.items,
      index: Math.min(s.index, Math.max(props.items.length - 1, 0)),
      rect: props.clientRect?.() ?? null,
      select: (item) => props.command(item),
    })
  }
  return {
    onStart: (props: SuggestionProps<PickerItem>) => {
      pickerStore.set({ index: 0 })
      sync(props)
    },
    onUpdate: sync,
    onKeyDown: ({ event }: { event: KeyboardEvent }) => {
      const s = pickerStore.get()
      if (!s.open || !current || !s.items.length) return false
      if (event.key === 'ArrowDown') {
        pickerStore.set({ index: (s.index + 1) % s.items.length })
        return true
      }
      if (event.key === 'ArrowUp') {
        pickerStore.set({ index: (s.index - 1 + s.items.length) % s.items.length })
        return true
      }
      if (event.key === 'Enter' || event.key === 'Tab') {
        const item = s.items[s.index]
        if (item) current.command(item)
        return true
      }
      if (event.key === 'Escape') {
        pickerStore.set({ open: false })
        return true
      }
      return false
    },
    onExit: () => {
      current = null
      pickerStore.set({ open: false, items: [], rect: null })
    },
  }
}
