// 「/」命令菜单：基于 @tiptap/suggestion，菜单本身由 React 组件 SlashMenu 渲染。
import { Extension, type Editor, type Range } from '@tiptap/core'
import Suggestion, { type SuggestionProps } from '@tiptap/suggestion'
import { expectNewMath } from './knowledge'

export interface SlashItem {
  title: string
  hint: string
  icon: string
  keywords: string[]
  run: (editor: Editor, range: Range) => void
}

export interface SlashState {
  open: boolean
  items: SlashItem[]
  index: number
  rect: DOMRect | null
  select: (item: SlashItem) => void
}

type Listener = (s: SlashState) => void
let state: SlashState = { open: false, items: [], index: 0, rect: null, select: () => {} }
const listeners = new Set<Listener>()
function setState(patch: Partial<SlashState>) {
  state = { ...state, ...patch }
  listeners.forEach((l) => l(state))
}
export const slashStore = {
  get: () => state,
  subscribe: (l: Listener) => {
    listeners.add(l)
    return () => {
      listeners.delete(l)
    }
  },
}

/** 选择文件并上传，由编辑器组件注入具体实现 */
export type FilePicker = (editor: Editor, kind: 'image' | 'file') => void

export function buildItems(pickFile: FilePicker, openAI?: (editor: Editor) => void): SlashItem[] {
  const ai: SlashItem[] = openAI
    ? [{ title: 'AI 写作', hint: '续写、生成大纲或按要求写作', icon: '✨', keywords: ['ai', 'xz', 'write', 'gpt'], run: (e, r) => { e.chain().focus().deleteRange(r).run(); openAI(e) } }]
    : []
  return [
    ...ai,
    { title: '正文', hint: '普通段落', icon: '¶', keywords: ['text', 'paragraph', 'zw'], run: (e, r) => e.chain().focus().deleteRange(r).setParagraph().run() },
    { title: '一级标题', hint: '大标题', icon: 'H1', keywords: ['h1', 'heading', 'bt'], run: (e, r) => e.chain().focus().deleteRange(r).setHeading({ level: 1 }).run() },
    { title: '二级标题', hint: '中标题', icon: 'H2', keywords: ['h2', 'heading', 'bt'], run: (e, r) => e.chain().focus().deleteRange(r).setHeading({ level: 2 }).run() },
    { title: '三级标题', hint: '小标题', icon: 'H3', keywords: ['h3', 'heading', 'bt'], run: (e, r) => e.chain().focus().deleteRange(r).setHeading({ level: 3 }).run() },
    { title: '待办清单', hint: '可勾选的任务', icon: '☑', keywords: ['todo', 'task', 'db'], run: (e, r) => e.chain().focus().deleteRange(r).toggleTaskList().run() },
    { title: '无序列表', hint: '项目符号列表', icon: '•', keywords: ['bullet', 'list', 'lb'], run: (e, r) => e.chain().focus().deleteRange(r).toggleBulletList().run() },
    { title: '有序列表', hint: '编号列表', icon: '1.', keywords: ['ordered', 'number', 'list', 'lb'], run: (e, r) => e.chain().focus().deleteRange(r).toggleOrderedList().run() },
    { title: '引用', hint: '引用一段话', icon: '❝', keywords: ['quote', 'yy'], run: (e, r) => e.chain().focus().deleteRange(r).toggleBlockquote().run() },
    { title: '代码块', hint: '等宽代码', icon: '</>', keywords: ['code', 'dm'], run: (e, r) => e.chain().focus().deleteRange(r).toggleCodeBlock().run() },
    { title: '表格', hint: '3 × 3 表格', icon: '▦', keywords: ['table', 'bg'], run: (e, r) => e.chain().focus().deleteRange(r).insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run() },
    { title: '页面链接', hint: '输入 [[ 链接到其他页面', icon: '↗', keywords: ['link', 'page', 'ym', 'lj', '[['], run: (e, r) => e.chain().focus().deleteRange(r).insertContent('[[').run() },
    { title: '公式块', hint: 'LaTeX 数学公式（$$）', icon: '∑', keywords: ['math', 'latex', 'formula', 'gs'], run: (e, r) => { expectNewMath(); e.chain().focus().deleteRange(r).insertContent({ type: 'mathBlock', attrs: { latex: '' } }).run() } },
    { title: '行内公式', hint: '段落中的公式（$…$）', icon: '√', keywords: ['math', 'inline', 'latex', 'gs'], run: (e, r) => { expectNewMath(); e.chain().focus().deleteRange(r).insertContent({ type: 'mathInline', attrs: { latex: '' } }).run() } },
    { title: 'Mermaid 图表', hint: '流程图、时序图、甘特图', icon: '⧉', keywords: ['mermaid', 'diagram', 'flow', 'chart', 'tb', 'lct'], run: (e, r) => e.chain().focus().deleteRange(r).insertContent({ type: 'codeBlock', attrs: { language: 'mermaid' }, content: [{ type: 'text', text: 'flowchart LR\n  A[提交申请] --> B{部门审批}\n  B -- 通过 --> C[财务复核]\n  B -- 驳回 --> A' }] }).run() },
    { title: '分割线', hint: '水平分隔', icon: '—', keywords: ['divider', 'hr', 'fgx'], run: (e, r) => e.chain().focus().deleteRange(r).setHorizontalRule().run() },
    { title: '图片', hint: '上传图片', icon: '🖼', keywords: ['image', 'picture', 'tp'], run: (e, r) => { e.chain().focus().deleteRange(r).run(); pickFile(e, 'image') } },
    { title: '附件', hint: '上传任意文件', icon: '📎', keywords: ['file', 'attachment', 'fj'], run: (e, r) => { e.chain().focus().deleteRange(r).run(); pickFile(e, 'file') } },
  ]
}

export function createSlashCommand(pickFile: FilePicker, openAI?: (editor: Editor) => void) {
  const all = buildItems(pickFile, openAI)
  return Extension.create({
    name: 'slashCommand',
    addProseMirrorPlugins() {
      return [
        Suggestion<SlashItem>({
          editor: this.editor,
          char: '/',
          startOfLine: false,
          items: ({ query }) => {
            const q = query.toLowerCase()
            return all.filter((i) => !q || i.title.includes(q) || i.keywords.some((k) => k.startsWith(q)))
          },
          command: ({ editor, range, props }) => props.run(editor, range),
          render: () => {
            let current: SuggestionProps<SlashItem> | null = null
            const sync = (props: SuggestionProps<SlashItem>) => {
              current = props
              setState({
                open: props.items.length > 0,
                items: props.items,
                index: Math.min(state.index, Math.max(props.items.length - 1, 0)),
                rect: props.clientRect?.() ?? null,
                select: (item) => props.command(item),
              })
            }
            return {
              onStart: (props) => {
                setState({ index: 0 })
                sync(props)
              },
              onUpdate: sync,
              onKeyDown: ({ event }) => {
                if (!state.open || !current) return false
                if (event.key === 'ArrowDown') {
                  setState({ index: (state.index + 1) % state.items.length })
                  return true
                }
                if (event.key === 'ArrowUp') {
                  setState({ index: (state.index - 1 + state.items.length) % state.items.length })
                  return true
                }
                if (event.key === 'Enter') {
                  const item = state.items[state.index]
                  if (item) current.command(item)
                  return true
                }
                if (event.key === 'Escape') {
                  setState({ open: false })
                  return true
                }
                return false
              },
              onExit: () => {
                current = null
                setState({ open: false, items: [], rect: null })
              },
            }
          },
        }),
      ]
    },
  })
}
