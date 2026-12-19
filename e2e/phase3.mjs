// 第三阶段端到端测试：附件解析（PDF 文字层、图片 OCR）、附件全文搜索、插入识别文字、
// 数据库自动化、API 令牌与正文接口、Webhook 推送记录、审计日志。
//
//   BASE_URL=https://localhost:8443 IGNORE_HTTPS_ERRORS=1 ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase3.mjs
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
  acceptDownloads: true,
})

// 用浏览器生成测试文件：带文字层的 PDF，以及一张只有像素的图片（需要 OCR）
async function fixtures() {
  const p = await ctx.newPage()
  await p.setContent(`<html><body style="font: 28px sans-serif; padding: 40px">
    <h1>Procurement Plan ${SUFFIX}</h1><p>The vendor review meeting is scheduled for Friday.</p></body></html>`)
  const pdf = await p.pdf({ format: 'A4' })
  await p.setViewportSize({ width: 900, height: 220 })
  await p.setContent(`<html><body style="margin:0;background:#fff;font: bold 64px sans-serif;padding:50px">INVOICE ${SUFFIX.toUpperCase()}</body></html>`)
  const png = await p.screenshot()
  await p.close()
  return { pdf, png }
}

const page = await ctx.newPage()
page.on('dialog', (d) => d.accept())
const api = async (method, path, data, token) => {
  token ??= await page.evaluate(() => localStorage.getItem('weimian.token'))
  const resp = await page.request.fetch(`${BASE}${path}`, { method, headers: { Authorization: `Bearer ${token}` }, data })
  if (resp.status() === 204) return { status: 204, body: null }
  return { status: resp.status(), body: resp.headers()['content-type']?.includes('json') ? await resp.json() : await resp.text() }
}
const until = async (fn, ms = 60000) => {
  const end = Date.now() + ms
  for (;;) {
    const v = await fn()
    if (v) return v
    if (Date.now() > end) throw new Error('等待超时')
    await new Promise((r) => setTimeout(r, 1000))
  }
}

try {
  const { pdf, png } = await fixtures()

  step('登录')
  await page.goto(BASE)
  await page.getByLabel('邮箱').fill(ADMIN.email)
  await page.getByLabel('密码').fill(ADMIN.password)
  await page.getByRole('button', { name: '登录' }).click()
  await page.getByText('团队空间').waitFor()

  step('新建页面并上传 PDF 与图片，后台自动解析')
  const created = await api('POST', '/api/pages', { title: `采购资料 ${SUFFIX}`, icon: '📎' })
  const pid = created.body.id
  for (const [name, buffer, mimeType] of [[`采购计划-${SUFFIX}.pdf`, pdf, 'application/pdf'], [`发票扫描-${SUFFIX}.png`, png, 'image/png']]) {
    const r = await page.request.post(`${BASE}/api/files`, {
      headers: { Authorization: `Bearer ${await page.evaluate(() => localStorage.getItem('weimian.token'))}` },
      multipart: { file: { name, mimeType, buffer }, page_id: pid },
    })
    assert.equal(r.status(), 201)
  }
  await page.goto(`${BASE}/p/${pid}`)
  await page.locator('.prose').waitFor()
  await page.getByTitle('附件与识别结果').click()
  await page.locator('.attachment').nth(1).waitFor()
  await until(async () => (await page.locator('.tag.status-done').count()) === 2)
  const ocr = await page.locator('.attachment', { hasText: '发票扫描' }).innerText()
  assert.match(ocr, /图片文字识别/)
  await shot(page, 'attachments')

  step('查看 OCR 文字并插入页面')
  await page.locator('.attachment', { hasText: '发票扫描' }).getByRole('button', { name: '查看文字' }).click()
  const text = await page.locator('.extracted-text').innerText()
  assert.match(text.toUpperCase(), new RegExp(`INVOICE`))
  await page.getByRole('button', { name: '插入到页面' }).click()
  await page.getByText('已把').waitFor()
  await page.keyboard.press('Escape')
  await page.locator('.prose', { hasText: '附件「发票扫描' }).waitFor()

  step('全文搜索命中 PDF 中的文字')
  await page.keyboard.press('Control+k')
  await page.locator('.search-input').fill('vendor review')
  const hit = page.locator('.search-hit', { hasText: `采购计划-${SUFFIX}.pdf` })
  await hit.waitFor()
  assert.match(await hit.innerText(), /vendor review/i)
  await shot(page, 'search-files')
  await page.keyboard.press('Escape')

  step('数据库自动化：状态改为「已完成」时自动填写日期并通知负责人')
  const db = (await api('POST', '/api/pages', { title: `需求池 ${SUFFIX}`, kind: 'database' })).body
  await page.goto(`${BASE}/p/${db.id}`)
  await page.locator('.db-table').waitFor()
  await page.getByRole('button', { name: '⚡ 自动化' }).click()
  await page.getByRole('button', { name: '＋ 新建自动化' }).click()
  await page.locator('.auto-name input').fill('完成后记录日期')
  const trig = page.locator('.auto-editor section').first()
  await trig.locator('select').nth(1).selectOption({ label: '状态' })
  await trig.locator('select').nth(2).selectOption({ label: '已完成' })
  const act = page.locator('.auto-action').first()
  await act.locator('select').first().selectOption('set_property')
  await act.locator('select').nth(1).selectOption({ label: '日期' })
  await act.locator('select').nth(2).selectOption('{{today}}')
  await page.getByRole('button', { name: '＋ 添加动作' }).click()
  const notify = page.locator('.auto-action').nth(1)
  await notify.locator('.auto-notify select').first().selectOption({ label: '字段「负责人」中的成员' })
  await shot(page, 'automation-editor')
  await page.getByRole('button', { name: '保存' }).click()
  await page.locator('.auto-item', { hasText: '完成后记录日期' }).waitFor()
  await shot(page, 'automations')
  await page.keyboard.press('Escape')

  const full = (await api('GET', `/api/databases/${db.id}`)).body
  const props = Object.fromEntries(full.schema.properties.map((p) => [p.name, p]))
  const done = props['状态'].options.find((o) => o.name === '已完成').id
  const me = (await api('GET', '/api/auth/me')).body
  const row = (await api('POST', `/api/databases/${db.id}/rows`, { title: '接入统一登录', properties: { [props['负责人'].id]: [me.id] } })).body
  await api('PATCH', `/api/rows/${row.id}`, { properties: { [props['状态'].id]: done } })
  const today = new Date().toLocaleDateString('sv-SE')
  await until(async () => {
    const d = (await api('GET', `/api/databases/${db.id}`)).body
    return d.rows.find((r) => r.id === row.id)?.properties[props['日期'].id] === today
  })
  const notes = (await api('GET', '/api/notifications')).body
  assert.ok(notes.some((n) => n.type === 'automation' && n.body.includes('完成后记录日期')))

  step('API 令牌：创建后用于读取和写入正文')
  await page.locator('.workspace').click()
  await page.getByRole('button', { name: '设置与成员' }).click()
  await page.locator('.tabs button', { hasText: 'API 令牌' }).click()
  await page.getByPlaceholder('令牌用途').fill(`同步脚本 ${SUFFIX}`)
  await page.locator('.inline-form select').first().selectOption('write')
  await page.getByRole('button', { name: '创建令牌' }).click()
  const token = (await page.locator('.token-value').innerText()).trim()
  assert.match(token, /^wm_/)
  await shot(page, 'tokens')
  const write = await api('POST', `/api/pages/${pid}/content`, { content: `## 接口写入 ${SUFFIX}\n\n- 由脚本追加`, mode: 'append' }, token)
  assert.equal(write.status, 200)
  const read = await api('GET', `/api/pages/${pid}/content?format=markdown`, undefined, token)
  assert.match(read.body.content, new RegExp(`接口写入 ${SUFFIX}`))
  assert.equal((await api('GET', '/api/tokens', undefined, token)).status, 403)

  step('Webhook：新建并发送测试，查看推送记录')
  await page.locator('.tabs button', { hasText: 'Webhook' }).click()
  await page.getByRole('button', { name: '＋ 新建 Webhook' }).click()
  await page.getByLabel('名称').fill(`OA 通知 ${SUFFIX}`)
  await page.getByLabel('推送地址').fill('http://api:8000/api/health')
  await page.getByRole('button', { name: '保存' }).click()
  const hook = page.locator('.hook', { hasText: `OA 通知 ${SUFFIX}` })
  await hook.getByRole('button', { name: '发送测试' }).click()
  // 健康检查接口不接受 POST，推送会失败并记录响应码
  await hook.locator('.tag.delivery-failed').waitFor({ timeout: 30000 })
  assert.match(await hook.locator('.deliveries').innerText(), /405/)
  await shot(page, 'webhooks')

  step('审计日志：能看到登录、令牌创建等记录')
  await page.locator('.tabs button', { hasText: '审计日志' }).click()
  await page.locator('.admin-table.audit tr.clickable', { hasText: '创建 Webhook' }).first().waitFor()
  const auditText = await page.locator('.admin-table.audit').innerText()
  for (const t of ['登录', '创建 API 令牌', '创建 Webhook']) assert.ok(auditText.includes(t), `审计日志缺少：${t}`)
  await page.locator('.admin-table.audit tr.clickable', { hasText: '创建 API 令牌' }).first().click()
  await page.locator('.audit-detail').waitFor()
  await shot(page, 'audit')

  // 清理测试 Webhook
  const hooks = (await api('GET', '/api/webhooks')).body
  for (const h of hooks.filter((x) => x.name.endsWith(SUFFIX))) await api('DELETE', `/api/webhooks/${h.id}`)
  console.log('第三阶段端到端测试全部通过')
} finally {
  await browser.close()
}
