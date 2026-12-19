// 端到端冒烟测试：两个浏览器会话同时编辑同一页面，验证实时协同、持久化、图片上传与搜索。
//
//   BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... node smoke.mjs
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { writeFileSync, mkdirSync } from 'node:fs'
import { execSync } from 'node:child_process'

const BASE = process.env.BASE_URL ?? 'http://localhost'
const ADMIN = { email: process.env.ADMIN_EMAIL ?? 'admin@example.com', password: process.env.ADMIN_PASSWORD ?? '' }
const OUT = process.env.OUT_DIR ?? 'test-results'
const SUFFIX = Date.now().toString(36)
const MEMBER = { email: `e2e-${SUFFIX}@weimian.local`, name: '测试同事', password: 'Member-pass-123' }
mkdirSync(OUT, { recursive: true })

const step = (name) => console.log(`• ${name}`)

async function login(browser, creds) {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 860 }, ignoreHTTPSErrors: !!process.env.IGNORE_HTTPS_ERRORS })
  const page = await ctx.newPage()
  await page.goto(BASE)
  await page.getByLabel('邮箱').fill(creds.email)
  await page.getByLabel('密码').fill(creds.password)
  await page.getByRole('button', { name: '登录' }).click()
  await page.getByText('团队空间').waitFor()
  return page
}

const browser = await chromium.launch()
try {
  step('管理员登录并创建成员账号')
  const a = await login(browser, ADMIN)
  const token = await a.evaluate(() => localStorage.getItem('weimian.token'))
  const created = await a.request.post(`${BASE}/api/users`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { email: MEMBER.email, name: MEMBER.name, password: MEMBER.password, role: 'member' },
  })
  assert.equal(created.status(), 201)

  step('新建页面、输入标题和正文')
  await a.getByRole('button', { name: '＋ 新建页面' }).first().click()
  await a.waitForURL(/\/p\//)
  const url = a.url()
  const title = `协同测试 ${SUFFIX}`
  await a.locator('.page-title').fill(title)
  await a.locator('.prose').click()
  await a.keyboard.type('/h1')
  await a.locator('.slash-menu').waitFor()
  await a.keyboard.press('Enter')
  await a.keyboard.type('季度目标')
  await a.keyboard.press('Enter')
  await a.keyboard.type('/待办')
  await a.keyboard.press('Enter')
  await a.keyboard.type('完成位面第一阶段')
  await a.locator('.sync-connected').waitFor()
  await a.locator('.prose h1', { hasText: '季度目标' }).waitFor()
  await a.locator('.prose ul[data-type="taskList"]', { hasText: '完成位面第一阶段' }).waitFor()

  step('第二位用户打开同一页面，看到已有内容')
  const b = await login(browser, MEMBER)
  await b.goto(url)
  await b.locator('.prose h1', { hasText: '季度目标' }).waitFor()
  await b.locator('.page-title').waitFor()
  assert.equal(await b.locator('.page-title').inputValue(), title)

  step('双方实时看到对方的输入和在线头像')
  await b.locator('.prose ul[data-type="taskList"] p').last().click()
  await b.keyboard.press('End')
  await b.keyboard.press('Enter')
  await b.keyboard.type('来自同事的补充')
  await a.locator('.prose', { hasText: '来自同事的补充' }).waitFor({ timeout: 5000 })
  await a.locator('.peers .avatar').first().waitFor()
  await b.locator('.peers .avatar').first().waitFor()
  await a.locator('.collaboration-carets__label', { hasText: MEMBER.name }).waitFor()

  step('同时输入不会丢字')
  await a.locator('.prose h1').click()
  await a.keyboard.press('End')
  await Promise.all([a.keyboard.type('（甲）', { delay: 20 }), b.keyboard.type('（乙）', { delay: 20 })])
  for (const p of [a, b]) {
    await p.locator('.prose', { hasText: '（甲）' }).waitFor()
    await p.locator('.prose', { hasText: '（乙）' }).waitFor()
  }

  step('粘贴上传图片')
  const png = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAKElEQVR42mNkYPhfz0AEYBxVSF+FjP8ZGBgYGBkYGEYVjiokXiEAPyMDE0r7d5sAAAAASUVORK5CYII=',
    'base64',
  )
  await a.locator('.prose p').last().click()
  await a.evaluate(async (b64) => {
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))
    const file = new File([bytes], '示意图.png', { type: 'image/png' })
    const dt = new DataTransfer()
    dt.items.add(file)
    document.querySelector('.prose').dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }))
  }, png.toString('base64'))
  const img = a.locator('.prose img[src^="/api/files/"]')
  await img.waitFor()
  await b.locator('.prose img[src^="/api/files/"]').waitFor()
  assert.ok(await b.locator('.prose img').evaluate((el) => el.complete && el.naturalWidth > 0), '对方的图片应能正常加载')

  await a.screenshot({ path: `${OUT}/editor-a.png` })
  await b.screenshot({ path: `${OUT}/editor-b.png` })

  step('页面树与标题同步')
  await a.locator('.tree-row', { hasText: title }).waitFor()

  step('所有人离开后重新打开，内容仍在（已写入数据库）')
  await b.context().close()
  await a.goto(`${BASE}/`)
  await a.waitForTimeout(3500)
  await a.goto(url)
  await a.locator('.prose', { hasText: '来自同事的补充' }).waitFor()
  await a.locator('.prose img').waitFor()

  step('全文搜索能搜到正文')
  await a.keyboard.press('Control+k')
  await a.locator('.search-input').fill('来自同事')
  await a.locator('.search-hit', { hasText: title }).waitFor()
  await a.screenshot({ path: `${OUT}/search.png` })
  await a.keyboard.press('Escape')

  step('移入回收站并恢复')
  a.on('dialog', (d) => d.accept())
  await a.locator('.page-bar .icon-btn[title="更多"]').click()
  await a.getByRole('button', { name: '移入回收站' }).click()
  await a.waitForURL(`${BASE}/`)
  assert.equal(await a.locator('.tree-row', { hasText: title }).count(), 0)
  await a.getByRole('button', { name: '回收站' }).click()
  await a.locator('.list-row', { hasText: title }).getByRole('button', { name: '恢复' }).click()
  await a.waitForURL(url)
  await a.locator('.prose', { hasText: '季度目标' }).waitFor()

  if (process.env.RESTART_CMD) {
    step('重启协同服务：编辑中的内容不丢失，浏览器自动重连')
    await a.locator('.prose p').last().click()
    await a.keyboard.press('End')
    await a.keyboard.type('重启前最后一句')
    await a.waitForTimeout(300) // 早于定时写回
    execSync(process.env.RESTART_CMD, { stdio: 'ignore' })
    await a.locator('.sync-connected').waitFor({ timeout: 30000 })
    await a.keyboard.type('，重连后继续')
    await a.waitForTimeout(3000)
    await a.reload()
    await a.locator('.prose', { hasText: '重启前最后一句，重连后继续' }).waitFor()
  }

  writeFileSync(`${OUT}/page-url.txt`, url)
  console.log('\n✔ 全部通过')
} finally {
  await browser.close()
}
