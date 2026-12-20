import { prefsStore, usePrefs, type Prefs } from '../lib/prefs'
import Modal from './Modal'

function Choice<K extends keyof Prefs>({ label, k, options }: { label: string; k: K; options: [Prefs[K], string][] }) {
  const prefs = usePrefs()
  return (
    <div className="pref-row">
      <span className="pref-label">{label}</span>
      <div className="seg">
        {options.map(([value, text]) => (
          <button key={String(value)} className={prefs[k] === value ? 'active' : ''} onClick={() => prefsStore.set({ [k]: value } as Partial<Prefs>)}>
            {text}
          </button>
        ))}
      </div>
    </div>
  )
}

function Toggle({ label, hint, k }: { label: string; hint: string; k: 'focus' | 'typewriter' | 'outline' | 'wordCount' }) {
  const prefs = usePrefs()
  return (
    <label className="pref-row">
      <span className="pref-label">
        {label}
        <span className="muted small">{hint}</span>
      </span>
      <span className="switch">
        <input type="checkbox" checked={prefs[k]} onChange={() => prefsStore.toggle(k)} />
        <span />
      </span>
    </label>
  )
}

/** 外观与写作偏好（仅保存在本机浏览器） */
export default function AppearanceDialog({ onClose }: { onClose: () => void }) {
  const prefs = usePrefs()
  return (
    <Modal title="外观与写作" onClose={onClose} width={520}>
      <div className="prefs">
        <Choice label="主题" k="theme" options={[['light', '浅色'], ['dark', '深色'], ['auto', '跟随系统']]} />
        <Choice label="正文宽度" k="width" options={[['normal', '标准'], ['wide', '较宽'], ['full', '全宽']]} />
        <Choice label="正文字体" k="font" options={[['sans', '黑体'], ['serif', '宋体']]} />
        <div className="pref-row">
          <span className="pref-label">字号</span>
          <span className="pref-range">
            <input type="range" min={13} max={20} value={prefs.fontSize} onChange={(e) => prefsStore.set({ fontSize: Number(e.target.value) })} />
            <span className="muted small">{prefs.fontSize}px</span>
          </span>
        </div>
        <div className="pop-divider" />
        <Toggle label="专注模式" hint="隐藏侧边栏，只突出当前段落（F8）" k="focus" />
        <Toggle label="打字机模式" hint="光标所在行始终位于屏幕中部（F9）" k="typewriter" />
        <Toggle label="显示大纲" hint="在页面右侧列出标题（Ctrl + Shift + O）" k="outline" />
        <Toggle label="显示字数统计" hint="页面右下角显示字数与阅读时间" k="wordCount" />
      </div>
    </Modal>
  )
}
