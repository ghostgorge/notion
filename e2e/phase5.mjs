// 第五阶段端到端测试：[[双向链接]]、反向链接、#标签、公式、Mermaid、智能粘贴、大纲与字数、源码模式、
// 关系图谱、标签页、命令面板、每日笔记、专注模式、深色主题、Markdown 库导出与再导入。
//
//   BASE_URL=https://localhost:8443 IGNORE_HTTPS_ERRORS=1 ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase5.mjs
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'

const BASE = process.env.BASE_URL ?? 'http://localhost'
const ADMIN = { email: process.env.ADMIN_EMAIL ?? 'admin@example.com', password: process.env.ADMIN_PASSWORD ?? '' }
const SHOTS = process.env.SHOTS_DIR
const SUFFIX = Date.now().toString(36)
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

const step = (name) => console.log(`• ${name}`)
const shot = async (page, name) => SHOTS && page.screenshot({ path: `${SHOTS}/${name}.png` })

const browser = await chromium.launch()
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: SHOTS ? 2 : 1,
  ignoreHTTPSErrors: !!process.env.IGNORE_HTTPS_ERRORS,
})
const page = await ctx.newPage()
page.on('dialog', (d) => d.accept())
const errors = []
page.on('pageerror', (e) => {
  console.error('[pageerror]', e.message)
  errors.push(e.message)
})
const api = async (method, path, data) => {
  const token = await page.evaluate(() => localStorage.getItem('weimian.token'))
  const resp = await page.request.fetch(`${BASE}${path}`, { method, headers: { Authorization: `Bearer ${token}` }, data })
  if (resp.status() === 204) return { status: 204, body: null }
  const type = resp.headers()['content-type'] ?? ''
  return { status: resp.status(), body: type.includes('json') ? await resp.json() : type.includes('zip') ? await resp.body() : await resp.text() }
}
const until = async (fn, ms = 20000) => {
  const end = Date.now() + ms
  for (;;) {
    const v = await fn()
    if (v) return v
    if (Date.now() > end) throw new Error('等待超时')
    await new Promise((r) => setTimeout(r, 500))
  }
}
const editor = () => page.locator('.ProseMirror').first()
const endOfDoc = async () => {
  await editor().click()
  await page.keyboard.press('Control+End')
}

try {
  step('登录')
  await page.goto(BASE)
  await page.getByLabel('邮箱').fill(ADMIN.email)
  await page.getByLabel('密码').fill(ADMIN.password)
  await page.getByRole('button', { name: '登录' }).click()
  await page.getByText('团队空间').waitFor()

  step('准备一个被引用的页面')
  const root = (await api('POST', '/api/pages', { title: `知识库示例 ${SUFFIX}`, icon: '📚' })).body
  const policy = (await api('POST', '/api/pages', {
    title: `差旅制度${SUFFIX}`,
    parent_id: root.id,
    markdown: '## 住宿\n\n每晚不超过 500 元。\n\n## 交通\n\n高铁二等座。',
  })).body

  step('在编辑器里输入 [[ 选择页面，插入双向链接')
  const note = (await api('POST', '/api/pages', { title: `报销指南 ${SUFFIX}`, parent_id: root.id, markdown: '# 报销指南\n\n## 说明' })).body
  await page.goto(`${BASE}/p/${note.id}`)
  await editor().waitFor()
  await endOfDoc()
  await page.keyboard.press('Enter')
  await page.keyboard.type(`报销前请阅读 [[差旅制度${SUFFIX}`)
  await page.locator('.picker-menu').getByText(`差旅制度${SUFFIX}`).waitFor()
  await page.keyboard.press('Enter')
  await editor().locator('.page-link', { hasText: `差旅制度${SUFFIX}` }).waitFor()

  step('输入 #标签（含层级）')
  await page.keyboard.type('并标注 #报销/差旅 ')
  await editor().locator('.tag-chip', { hasText: '#报销/差旅' }).waitFor()

  step('输入 $行内公式$ 与 $$ 公式块')
  await page.keyboard.type('合计 $x_1+x_2$')
  await editor().locator('.math-inline .katex').waitFor()
  await page.keyboard.press('End')
  await page.keyboard.press('Enter')
  await page.keyboard.type('$$')
  await page.keyboard.press('Enter')
  await page.locator('.math-editor textarea:focus').waitFor()
  await page.keyboard.type('\\sum_{i=1}^{n} c_i')
  await page.locator('.math-preview .katex').waitFor()
  await page.keyboard.press('Control+Enter')
  await editor().locator('.math-block .katex-display').waitFor()

  step('插入 Mermaid 图表，实时预览')
  await page.keyboard.type('/mermaid')
  await page.locator('.slash-menu').getByText('Mermaid 图表').waitFor()
  await page.keyboard.press('Enter')
  await editor().locator('.mermaid-preview svg').waitFor({ timeout: 20000 })
  await editor().click({ position: { x: 5, y: 5 } })
  await shot(page, 'p5-editor')

  step('后端同步了链接与标签：被引用页面出现反向链接')
  await until(async () => (await api('GET', `/api/pages/${policy.id}/backlinks`)).body.links?.some((l) => l.id === note.id))
  const tags = (await api('GET', '/api/tags')).body
  assert.ok(tags.some((t) => t.name === '报销/差旅'))
  const md = (await api('GET', `/api/pages/${note.id}/content`)).body.content
  assert.ok(md.includes(`[差旅制度${SUFFIX}](/p/${policy.id})`), md)
  assert.ok(md.includes('#报销/差旅') && md.includes('$x_1+x_2$') && md.includes('```mermaid'), md)

  step('悬停页面链接显示预览')
  await editor().locator('.page-link').first().hover()
  await page.locator('.link-preview').getByText('每晚不超过 500 元').waitFor()
  await shot(page, 'p5-hover-preview')
  await page.mouse.move(5, 450)

  step('大纲与字数统计')
  await page.locator('.page-bar button[title^="大纲"]').click()
  await page.locator('.outline-item', { hasText: '说明' }).waitFor()
  assert.match(await page.locator('.status-bar').innerText(), /字/)
  await page.locator('.page-bar button[title^="大纲"]').click()

  step('智能粘贴：粘贴 Markdown 文本自动转换格式')
  await endOfDoc()
  await page.keyboard.press('Enter')
  await page.evaluate((title) => {
    const dt = new DataTransfer()
    dt.setData('text/plain', `### 粘贴的小节\n\n- 第一条，见 [[${title}]]\n- **第二条**\n`)
    document.querySelector('.ProseMirror').dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }))
  }, `差旅制度${SUFFIX}`)
  await editor().locator('h3', { hasText: '粘贴的小节' }).waitFor()
  await editor().locator('li strong', { hasText: '第二条' }).waitFor()
  assert.equal(await editor().locator('li .page-link').count(), 1)

  step('源码模式查看与修改 Markdown')
  await page.keyboard.press('Control+/')
  const source = page.locator('.source-editor')
  await source.waitFor()
  assert.ok((await source.inputValue()).includes('#报销/差旅'))
  await source.press('Control+End')
  await source.type('\n\n## 源码追加的章节\n')
  await shot(page, 'p5-source')
  await page.getByRole('button', { name: '保存' }).click()
  await editor().locator('h2', { hasText: '源码追加的章节' }).waitFor()

  step('点击链接跳转，被引用页面底部显示反向链接')
  await editor().locator('.page-link').first().click()
  await page.waitForURL(`**/p/${policy.id}`)
  await page.locator('.backlinks .ref-card', { hasText: `报销指南 ${SUFFIX}` }).waitFor()
  await page.locator('.backlinks').scrollIntoViewIfNeeded()
  await shot(page, 'p5-backlinks')

  step('点击未创建的 [[页面]] 即可创建')
  await endOfDoc()
  await page.keyboard.press('Enter')
  await page.keyboard.type(`另见 [[待写的页面${SUFFIX}`)
  await page.locator('.picker-menu').getByText(`链接到新页面「待写的页面${SUFFIX}」`).waitFor()
  await page.keyboard.press('Enter')
  const unresolved = editor().locator('.page-link.unresolved')
  await unresolved.waitFor()
  await unresolved.click()
  await page.waitForURL((u) => !u.pathname.endsWith(policy.id))
  await until(async () => (await page.locator('.page-title').inputValue()) === `待写的页面${SUFFIX}`)

  step('标签页：层级标签与页面列表')
  await page.goto(`${BASE}/tags`)
  await page.locator('.tag-row', { hasText: '#报销' }).first().click()
  await page.locator('.tags-pages .ref-card', { hasText: `报销指南 ${SUFFIX}` }).waitFor()
  await shot(page, 'p5-tags')

  step('关系图谱（全局与局部）')
  await page.goto(`${BASE}/graph`)
  await page.locator('.graph-canvas canvas').waitFor()
  await page.locator('.graph-opt', { hasText: '显示标签' }).locator('input').check()
  await page.waitForTimeout(2500)
  assert.match(await page.locator('.graph-toolbar').innerText(), /个页面/)
  await shot(page, 'p5-graph')
  await page.goto(`${BASE}/p/${note.id}`)
  await page.locator('.page-bar button[title="局部关系图谱"]').click()
  await page.locator('.graph-modal canvas').waitFor()
  await page.waitForTimeout(1500)
  await shot(page, 'p5-local-graph')
  await page.keyboard.press('Escape')

  step('命令面板打开今日笔记')
  await page.keyboard.press('Control+Shift+P')
  await page.locator('.palette .search-input').fill('今日笔记')
  await shot(page, 'p5-palette')
  await page.keyboard.press('Enter')
  const today = new Date()
  const ymd = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`
  await until(async () => /^\d{4}-\d{2}-\d{2}$/.test(await page.locator('.page-title').inputValue()))
  const dailyTitle = await page.locator('.page-title').inputValue()
  assert.ok(Math.abs(new Date(dailyTitle) - new Date(ymd)) <= 86400000, `${dailyTitle} vs ${ymd}`)
  await editor().getByText('今日计划').waitFor()

  step('专注模式与深色主题')
  await page.goto(`${BASE}/p/${note.id}`)
  await editor().waitFor()
  await page.keyboard.press('F8')
  await page.locator('.app.sidebar-collapsed').waitFor()
  assert.ok(await page.evaluate(() => document.documentElement.classList.contains('focus-mode')))
  await page.keyboard.press('F8')
  await page.keyboard.press('Control+Shift+P')
  await page.locator('.palette .search-input').fill('深色主题')
  await page.keyboard.press('Enter')
  await until(() => page.evaluate(() => document.documentElement.dataset.theme === 'dark'))
  await page.waitForTimeout(800)
  await shot(page, 'p5-dark')
  await page.keyboard.press('Control+Shift+P')
  await page.locator('.palette .search-input').fill('浅色主题')
  await page.keyboard.press('Enter')
  await until(() => page.evaluate(() => document.documentElement.dataset.theme === 'light'))

  step('导出 Markdown 库（zip）并通过导入对话框再导入')
  const zip = await api('GET', `/api/pages/${root.id}/export/vault`)
  assert.equal(zip.status, 200)
  assert.ok(zip.body.length > 200)
  await page.goto(BASE)
  await page.locator('.sidebar-new').click()
  await page.getByText('导入 Markdown', { exact: false }).first().click()
  await page.locator('input[type=file]').setInputFiles({ name: `示例库-${SUFFIX}.zip`, mimeType: 'application/zip', buffer: zip.body })
  await page.waitForURL('**/p/**')
  await until(async () => (await page.locator('.page-title').inputValue()) === `示例库-${SUFFIX}`)
  const pages = (await api('GET', '/api/pages')).body
  const imported = pages.find((p) => p.title === `示例库-${SUFFIX}`)
  const copy = pages.find((p) => p.title === `报销指南 ${SUFFIX}` && p.parent_id === imported.id)
  const copyPolicy = pages.find((p) => p.title === `差旅制度${SUFFIX}` && p.parent_id === imported.id)
  assert.ok(copy && copyPolicy, '再导入后保留目录结构')
  const copyMd = (await api('GET', `/api/pages/${copy.id}/content`)).body.content
  assert.ok(copyMd.includes(`/p/${copyPolicy.id}`), '再导入后链接指向新副本')

  assert.deepEqual(errors, [])
  console.log('✓ 第五阶段端到端测试通过')
} catch (err) {
  await shot(page, 'p5-failure')
  console.error(err)
  process.exitCode = 1
} finally {
  await browser.close()
}
