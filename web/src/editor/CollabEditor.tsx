import { useEffect, useMemo, useRef, useState } from 'react'
import { EditorContent, useEditor, type Editor } from '@tiptap/react'
import { BubbleMenu } from '@tiptap/react/menus'
import AIWriter, { aiStore } from './AIWriter'
import StarterKit from '@tiptap/starter-kit'
import Collaboration from '@tiptap/extension-collaboration'
import CollaborationCaret from '@tiptap/extension-collaboration-caret'
import { TaskItem, TaskList } from '@tiptap/extension-list'
import { TableKit } from '@tiptap/extension-table'
import Image from '@tiptap/extension-image'
import Highlight from '@tiptap/extension-highlight'
import { Focus, Placeholder } from '@tiptap/extensions'
import DragHandle from '@tiptap/extension-drag-handle-react'
import * as Y from 'yjs'
import { WebsocketProvider } from 'y-websocket'
import { api, collabUrl, tokenStore, type User } from '../lib/api'
import { colorFor, formatSize } from '../lib/util'
import { createSlashCommand } from './slash'
import SlashMenu from './SlashMenu'
import PickerMenu from './PickerMenu'
import MathEditor from './MathEditor'
import { CodeBlockPlus, MathBlock, MathInline, PageLink, Tag, Typewriter } from './knowledge'
import { looksLikeMarkdown } from '../lib/markdown'
import { Grip } from '../components/Icons'

export type SyncStatus = 'connecting' | 'connected' | 'disconnected'

export interface Peer {
  clientId: number
  name: string
  color: string
}

interface Props {
  pageId: string
  user: User
  readOnly?: boolean
  aiEnabled?: boolean
  pageTitle?: string
  maxUploadMb: number
  onStatus: (s: SyncStatus) => void
  onPeers: (p: Peer[]) => void
  /** 编辑器就绪 / 卸载时回调（大纲、字数统计使用） */
  onEditor?: (e: Editor | null) => void
  /** 点击尚未创建的 [[页面]] 时新建页面，返回新页面 id */
  onCreateLinkedPage?: (title: string) => Promise<string | null>
}

/** 负责建立 Yjs 文档与 WebSocket 连接；连接就绪后再挂载编辑器。 */
export default function CollabEditor(props: Props) {
  const { pageId, onStatus, onPeers } = props
  const [session, setSession] = useState<{ doc: Y.Doc; provider: WebsocketProvider } | null>(null)

  useEffect(() => {
    const doc = new Y.Doc()
    const provider = new WebsocketProvider(collabUrl(), pageId, doc, {
      params: { token: tokenStore.get() ?? '' },
      maxBackoffTime: 5000,
    })
    provider.on('status', ({ status }: { status: SyncStatus }) => onStatus(status))
    const updatePeers = () => {
      const peers: Peer[] = []
      provider.awareness.getStates().forEach((s, clientId) => {
        if (s.user && clientId !== doc.clientID) peers.push({ clientId, name: s.user.name, color: s.user.color })
      })
      onPeers(peers)
    }
    provider.awareness.on('change', updatePeers)
    setSession({ doc, provider })
    return () => {
      provider.awareness.off('change', updatePeers)
      provider.destroy()
      doc.destroy()
      setSession(null)
    }
  }, [pageId, onStatus, onPeers])

  if (!session) return null
  return <EditorInner key={pageId} {...props} doc={session.doc} provider={session.provider} />
}

function EditorInner({
  pageId,
  user,
  readOnly = false,
  aiEnabled = false,
  pageTitle = '',
  maxUploadMb,
  doc,
  provider,
  onEditor,
  onCreateLinkedPage,
}: Props & { doc: Y.Doc; provider: WebsocketProvider }) {
  const createRef = useRef(onCreateLinkedPage)
  createRef.current = onCreateLinkedPage
  const fileInput = useRef<HTMLInputElement>(null)
  const pending = useRef<{ editor: Editor; kind: 'image' | 'file' } | null>(null)
  const editorRef = useRef<Editor | null>(null)
  const [uploading, setUploading] = useState(0)

  const uploadFiles = async (editor: Editor, files: File[], pos?: number) => {
    for (const file of files) {
      if (file.size > maxUploadMb * 1024 * 1024) {
        alert(`「${file.name}」超过 ${maxUploadMb} MB 上限`)
        continue
      }
      setUploading((n) => n + 1)
      try {
        const info = await api.upload(file, pageId)
        const chain = editor.chain().focus()
        if (pos !== undefined) chain.setTextSelection(pos)
        if (info.mime.startsWith('image/')) chain.setImage({ src: info.url, alt: info.name }).run()
        else
          chain
            .insertContent([
              { type: 'text', text: `📎 ${info.name}（${formatSize(info.size)}）`, marks: [{ type: 'link', attrs: { href: info.url, target: '_blank' } }] },
              { type: 'text', text: ' ' },
            ])
            .run()
      } catch (err) {
        alert(err instanceof Error ? `上传失败：${err.message}` : '上传失败')
      } finally {
        setUploading((n) => n - 1)
      }
    }
  }

  const extensions = useMemo(
    () => [
      StarterKit.configure({ undoRedo: false, codeBlock: false, link: { openOnClick: false, autolink: true } }),
      CodeBlockPlus,
      PageLink.configure({ createPage: (title) => createRef.current?.(title) ?? Promise.resolve(null) }),
      Tag,
      MathInline,
      MathBlock,
      Typewriter,
      Focus.configure({ className: 'has-focus', mode: 'shallowest' }),
      Placeholder.configure({
        placeholder: ({ node }) => (node.type.name === 'heading' ? '标题' : '输入「/」插入内容，或直接开始写作…'),
      }),
      TaskList,
      TaskItem.configure({ nested: true }),
      TableKit.configure({ table: { resizable: true } }),
      Image.configure({ allowBase64: false }),
      Highlight,
      Collaboration.configure({ document: doc }),
      CollaborationCaret.configure({ provider, user: { name: user.name, color: colorFor(user.id) } }),
      createSlashCommand((editor, kind) => {
        pending.current = { editor, kind }
        if (fileInput.current) {
          fileInput.current.accept = kind === 'image' ? 'image/*' : ''
          fileInput.current.click()
        }
      }, aiEnabled ? (e) => aiStore.open(e, 'cursor') : undefined),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [doc, provider],
  )

  const editor = useEditor(
    {
      extensions,
      editable: !readOnly,
      editorProps: {
        attributes: { class: 'prose', spellcheck: 'false' },
        handlePaste: (view, event) => {
          const editor = editorRef.current
          if (!editor) return false
          const files = Array.from(event.clipboardData?.files ?? [])
          if (files.length) {
            uploadFiles(editor, files)
            return true
          }
          // 智能粘贴：剪贴板里是 Markdown 纯文本时，按 Markdown 解析（与导入使用同一套规则，含 [[链接]]、#标签、公式）
          const text = event.clipboardData?.getData('text/plain') ?? ''
          const html = event.clipboardData?.getData('text/html') ?? ''
          const richHtml = /<(p|h[1-6]|li|table|pre|blockquote|img)[\s>]/i.test(html)
          // Ctrl + Shift + V 表示「粘贴为纯文本」，不做转换
          const plain = (view as unknown as { input?: { shiftKey?: boolean } }).input?.shiftKey
          if (plain || richHtml || view.state.selection.$from.parent.type.spec.code || !looksLikeMarkdown(text)) return false
          const { from, to } = view.state.selection
          api
            .convertMarkdown(text)
            .then(({ nodes }) => {
              if (!nodes.length) return
              const single = nodes.length === 1 && nodes[0].type === 'paragraph'
              editor.chain().focus().insertContentAt({ from, to }, single ? (nodes[0].content ?? []) : nodes).run()
            })
            .catch(() => editor.chain().focus().insertContentAt({ from, to }, text).run())
          return true
        },
        handleDrop: (view, event, _slice, moved) => {
          const files = Array.from(event.dataTransfer?.files ?? [])
          if (moved || !files.length || !editorRef.current) return false
          const pos = view.posAtCoords({ left: event.clientX, top: event.clientY })?.pos
          uploadFiles(editorRef.current, files, pos)
          return true
        },
        handleClickOn: (_view, _pos, _node, _nodePos, event) => {
          // 编辑器内的链接：Ctrl/⌘ + 点击在新窗口打开
          const a = (event.target as HTMLElement).closest('a')
          if (a && (event.ctrlKey || event.metaKey)) {
            window.open(a.getAttribute('href') ?? '', '_blank', 'noopener')
            return true
          }
          return false
        },
      },
    },
    [extensions],
  )
  editorRef.current = editor

  useEffect(() => {
    onEditor?.(editor)
    return () => onEditor?.(null)
  }, [editor, onEditor])

  return (
    <div className="editor-wrap">
      {editor && !readOnly && (
        <>
          <DragHandle editor={editor}>
            <div className="drag-grip" title="拖动以移动块">
              <Grip />
            </div>
          </DragHandle>
          <BubbleMenu editor={editor} className="bubble-menu popover">
            {aiEnabled && (
              <button className="ai-bubble" title="AI 写作：润色、纠错、翻译…" onClick={() => aiStore.open(editor, 'selection')}>
                ✨ AI
              </button>
            )}
            <FormatButton editor={editor} mark="bold" label="B" title="加粗 Ctrl+B" />
            <FormatButton editor={editor} mark="italic" label="I" title="斜体 Ctrl+I" />
            <FormatButton editor={editor} mark="underline" label="U" title="下划线 Ctrl+U" />
            <FormatButton editor={editor} mark="strike" label="S" title="删除线" />
            <FormatButton editor={editor} mark="code" label="</>" title="行内代码" />
            <FormatButton editor={editor} mark="highlight" label="✎" title="高亮" />
            <button
              className={editor.isActive('link') ? 'active' : ''}
              title="链接"
              onClick={() => {
                if (editor.isActive('link')) return editor.chain().focus().unsetLink().run()
                const href = prompt('链接地址：')
                if (href) editor.chain().focus().setLink({ href }).run()
              }}
            >
              🔗
            </button>
          </BubbleMenu>
        </>
      )}
      <EditorContent editor={editor} />
      <SlashMenu />
      <PickerMenu />
      <MathEditor />
      {editor && aiEnabled && !readOnly && <AIWriter editor={editor} pageTitle={pageTitle} />}
      {uploading > 0 && <div className="upload-toast">正在上传 {uploading} 个文件…</div>}
      <input
        ref={fileInput}
        type="file"
        hidden
        multiple
        onChange={(e) => {
          const files = Array.from(e.target.files ?? [])
          e.target.value = ''
          if (pending.current && files.length) uploadFiles(pending.current.editor, files)
          pending.current = null
        }}
      />
    </div>
  )
}

function FormatButton({ editor, mark, label, title }: { editor: Editor; mark: string; label: string; title: string }) {
  return (
    <button
      className={editor.isActive(mark) ? 'active' : ''}
      title={title}
      onClick={() => editor.chain().focus().toggleMark(mark).run()}
    >
      {label}
    </button>
  )
}
