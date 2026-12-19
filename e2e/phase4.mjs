// 第四阶段端到端测试：语义检索、知识问答（引用跳转）、编辑器写作助手（选中改写、斜杠续写）。
// 需要可用的大模型与向量接口；测试环境可用 e2e/mock-llm.compose.yml 启动模拟服务。
//
//   BASE_URL=https://localhost:8443 IGNORE_HTTPS_ERRORS=1 ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase4.mjs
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
page.on('pageerror', (e) => console.error('[pageerror]', e.message))
const api = async (method, path, data) => {
  const token = await page.evaluate(() => localStorage.getItem('weimian.token'))
  const resp = await page.request.fetch(`${BASE}${path}`, { method, headers: { Authorization: `Bearer ${token}` }, data })
  if (resp.status() === 204) return { status: 204, body: null }
  return { status: resp.status(), body: resp.headers()['content-type']?.includes('json') ? await resp.json() : await resp.text() }
}
const until = async (fn, ms = 90000) => {
  const end = Date.now() + ms
  for (;;) {
    const v = await fn()
    if (v) return v
    if (Date.now() > end) throw new Error('等待超时')
    await new Promise((r) => setTimeout(r, 1000))
  }
}

try {
  step('登录并确认 AI 能力已开启')
  await page.goto(BASE)
  await page.getByLabel('邮箱').fill(ADMIN.email)
  await page.getByLabel('密码').fill(ADMIN.password)
  await page.getByRole('button', { name: '登录' }).click()
  await page.getByText('团队空间').waitFor()
  const cfg = (await api('GET', '/api/config')).body
  assert.equal(cfg.ai_enabled, true, '需要开启 AI_ENABLED')
  assert.equal(cfg.semantic_search, true, '需要开启 EMBEDDING_ENABLED')

  step('写入两份制度文档，等待后台建立向量索引')
  const travel = (await api('POST', '/api/pages', { title: `出差管理办法 ${SUFFIX}`, icon: '🧳' })).body
  await api('POST', `/api/pages/${travel.id}/content`, {
    format: 'markdown',
    mode: 'replace',
    content: '出差住宿标准：每晚不超过 500 元。\n\n出差费用实报实销，需部门负责人审批。',
  })
  const leave = (await api('POST', '/api/pages', { title: `年假制度 ${SUFFIX}`, icon: '🏖️' })).body
  await api('POST', `/api/pages/${leave.id}/content`, {
    format: 'markdown',
    mode: 'replace',
    content: '入职满一年的员工每年享有 5 天带薪年假，可分次使用。',
  })

  step('语义检索：搜索词不出现在原文中也能找到')
  const hit = await until(async () => {
    const r = await api('GET', `/api/search?q=${encodeURIComponent('差旅开销')}`)
    return r.body.find?.((h) => h.id === travel.id)
  })
  assert.equal(hit.match, 'semantic')
  const kw = await api('GET', `/api/search?q=${encodeURIComponent('差旅开销')}&mode=keyword`)
  assert.ok(!kw.body.some((h) => h.id === travel.id), '纯关键词检索不应命中')
  await page.keyboard.press('Control+k')
  await page.locator('.search-input').fill('差旅开销')
  await page.locator('.search-file-tag.semantic').first().waitFor()
  await shot(page, 'search-semantic')
  await page.keyboard.press('Escape')

  step('知识问答：回答带引用，点击引用跳转到来源页面')
  await page.getByRole('button', { name: '知识问答' }).click()
  await page.getByPlaceholder('输入问题，Enter 发送，Shift + Enter 换行').fill(`出差住宿每晚的标准是多少？${SUFFIX}`)
  await page.keyboard.press('Enter')
  await page.locator('.ask-sources').waitFor()
  await until(async () => (await page.locator('.ask-answer').innerText()).includes('500'), 30000)
  await page.locator('.ask-answer .cite').first().waitFor()
  assert.ok(await page.locator('.ask-source', { hasText: `出差管理办法 ${SUFFIX}` }).count())
  await shot(page, 'ask')

  // 追问：沿用上一轮问题检索
  await page.getByPlaceholder('输入问题，Enter 发送，Shift + Enter 换行').fill(`年假有几天？${SUFFIX}`)
  await page.keyboard.press('Enter')
  await until(async () => (await page.locator('.ask-turn').nth(1).locator('.ask-answer').innerText().catch(() => '')).includes('5'), 30000)
  await page.locator('.ask-turn').first().locator('.ask-answer .cite').first().click()
  await page.waitForURL(`**/p/${travel.id}`)

  step('写作助手：选中文字后润色并替换')
  await page.locator('.prose p', { hasText: '出差住宿标准' }).waitFor()
  await page.locator('.prose p', { hasText: '出差住宿标准' }).click({ clickCount: 3 })
  await page.locator('.ai-bubble').click()
  await page.locator('.ai-panel').getByRole('button', { name: '润色' }).click()
  await until(async () => (await page.locator('.ai-result').innerText()).includes('【AI】'), 30000)
  await page.getByRole('button', { name: '替换选中内容' }).waitFor()
  await shot(page, 'ai-writer')
  await page.getByRole('button', { name: '替换选中内容' }).click()
  await page.locator('.prose p', { hasText: '【AI】出差住宿标准' }).waitFor()
  assert.equal(await page.locator('.ai-panel').count(), 0)

  step('写作助手：斜杠命令在光标处续写')
  await page.locator('.prose p', { hasText: '实报实销' }).click()
  await page.keyboard.press('End')
  await page.keyboard.press('Enter')
  await page.keyboard.type('/AI')
  await page.locator('.slash-menu').getByText('AI 写作').click()
  await page.locator('.ai-panel').getByRole('button', { name: '续写' }).click()
  await page.getByRole('button', { name: '插入到下方' }).waitFor({ timeout: 30000 })
  await page.getByRole('button', { name: '插入到下方' }).click()
  await page.locator('.prose', { hasText: '后续将在下周例会上确认' }).waitFor()

  step('写入内容同步到索引：新内容可被问答检索到')
  await until(async () => {
    const r = await api('POST', '/api/ai/ask', { question: '下周例会确认什么', stream: false, page_id: travel.id })
    return r.status === 200 && r.body.sources.some((s) => s.page_id === travel.id)
  })

  console.log('\n第四阶段端到端测试全部通过 ✅')
} catch (err) {
  await shot(page, 'phase4-failure')
  console.error(err)
  process.exitCode = 1
} finally {
  await browser.close()
}
