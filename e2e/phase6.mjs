// 第六阶段端到端测试：双因素认证（启用、两步登录、恢复码）、组织强制双因素、防泄密水印、
// 管理后台（概览 / 安全与合规 / 授权）、对外分享链接（密码、外部访问、撤销）、强制下线、安全响应头。
//
//   BASE_URL=https://localhost:8443 IGNORE_HTTPS_ERRORS=1 ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase6.mjs
// 结束时会恢复组织设置并关闭管理员的双因素认证，不影响其他测试脚本。
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { createHmac } from 'node:crypto'
import { mkdirSync } from 'node:fs'

const BASE = process.env.BASE_URL ?? 'http://localhost'
const ADMIN = { email: process.env.ADMIN_EMAIL ?? 'admin@example.com', password: process.env.ADMIN_PASSWORD ?? '' }
const SHOTS = process.env.SHOTS_DIR
const SUFFIX = Date.now().toString(36)
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

const step = (name) => console.log(`• ${name}`)
const shot = async (page, name) => SHOTS && page.screenshot({ path: `${SHOTS}/${name}.png` })

// RFC 6238 动态验证码
function totp(secret, offset = 0) {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
  let bits = ''
  for (const c of secret.replace(/\s|=/g, '').toUpperCase()) bits += alphabet.indexOf(c).toString(2).padStart(5, '0')
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)))
  const counter = Buffer.alloc(8)
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + offset))
  const h = createHmac('sha1', key).update(counter).digest()
  const o = h[h.length - 1] & 0xf
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, '0')
}

const browser = await chromium.launch()
const ctxOpts = { viewport: { width: 1440, height: 900 }, deviceScaleFactor: SHOTS ? 2 : 1, ignoreHTTPSErrors: !!process.env.IGNORE_HTTPS_ERRORS }
const ctx = await browser.newContext(ctxOpts)
const page = await ctx.newPage()
page.on('dialog', (d) => d.accept())
const errors = []
page.on('pageerror', (e) => {
  console.error('[pageerror]', e.message)
  errors.push(e.message)
})
const api = async (method, path, data, p = page) => {
  const token = await p.evaluate(() => localStorage.getItem('weimian.token'))
  const resp = await p.request.fetch(`${BASE}${path}`, { method, headers: { Authorization: `Bearer ${token}` }, data })
  if (resp.status() === 204) return { status: 204, body: null }
  const type = resp.headers()['content-type'] ?? ''
  return { status: resp.status(), body: type.includes('json') ? await resp.json() : await resp.text() }
}
const openSettings = async (tab) => {
  await page.locator('.workspace-name').click()
  await page.getByRole('button', { name: '设置与成员' }).click()
  await page.locator('.tabs').getByRole('button', { name: tab, exact: true }).click()
}
const closeModal = () => page.locator('.modal-head .icon-btn').click()
const loginForm = async (p, email, password) => {
  await p.getByLabel(/邮箱/).fill(email)
  await p.getByLabel('密码').fill(password)
  await p.getByRole('button', { name: '登录' }).click()
}

let secret = ''
let recovery = []
try {
  step('安全响应头')
  const head = await page.request.get(BASE + '/')
  const csp = head.headers()['content-security-policy'] ?? ''
  assert.ok(csp.includes("script-src 'self'") && csp.includes("frame-ancestors 'self'"), '首页带内容安全策略')
  assert.equal(head.headers()['x-content-type-options'], 'nosniff')

  step('登录')
  await page.goto(BASE)
  await loginForm(page, ADMIN.email, ADMIN.password)
  await page.getByText('团队空间').waitFor()

  step('启用双因素认证')
  await openSettings('登录安全')
  await page.getByRole('button', { name: '启用双因素认证' }).click()
  await page.locator('.mfa-setup img').waitFor()
  secret = (await page.locator('.mfa-secret').innerText()).replace(/\s/g, '')
  await page.getByLabel(/6 位验证码/).fill(totp(secret))
  await shot(page, 'p6-mfa-setup')
  await page.getByRole('button', { name: '启用', exact: true }).click()
  await page.getByTestId('recovery-codes').waitFor()
  recovery = (await page.getByTestId('recovery-codes').locator('code').allInnerTexts()).map((s) => s.trim())
  assert.equal(recovery.length, 8)
  await page.getByRole('button', { name: '我已保存' }).click()
  await page.getByText('已启用', { exact: true }).waitFor()
  await closeModal()

  step('两步登录：密码 + 动态验证码')
  const ctx2 = await browser.newContext(ctxOpts)
  const p2 = await ctx2.newPage()
  await p2.goto(BASE)
  await loginForm(p2, ADMIN.email, ADMIN.password)
  await p2.getByText('已启用双因素认证').waitFor()
  await shot(p2, 'p6-login-otp')
  await p2.getByLabel('验证码').fill('000000' === totp(secret) ? '111111' : '000000')
  await p2.getByRole('button', { name: '验证' }).click()
  await p2.locator('.form-error').getByText('验证码错误').waitFor()
  await p2.getByLabel('验证码').fill(totp(secret))
  await p2.getByRole('button', { name: '验证' }).click()
  await p2.getByText('团队空间').waitFor()

  step('恢复码登录（一次性）')
  const ctx3 = await browser.newContext(ctxOpts)
  const p3 = await ctx3.newPage()
  await p3.goto(BASE)
  await loginForm(p3, ADMIN.email, ADMIN.password)
  await p3.getByLabel('验证码').fill(recovery[0])
  await p3.getByRole('button', { name: '验证' }).click()
  await p3.getByText('团队空间').waitFor()

  step('退出所有设备：其他会话立即失效')
  await p3.locator('.workspace-name').click()
  await p3.getByRole('button', { name: '设置与成员' }).click()
  await p3.locator('.tabs').getByRole('button', { name: '登录安全' }).click()
  p3.on('dialog', (d) => d.accept())
  await p3.getByRole('button', { name: '退出所有设备' }).click()
  await p3.getByRole('button', { name: '登录' }).waitFor()
  assert.equal((await api('GET', '/api/auth/me', undefined, p2)).status, 401, '另一设备已下线')
  assert.equal((await api('GET', '/api/auth/me')).status, 401, '本设备同样下线')
  await ctx2.close()
  await ctx3.close()
  await page.reload()
  await loginForm(page, ADMIN.email, ADMIN.password)
  await page.getByLabel('验证码').fill(totp(secret))
  await page.getByRole('button', { name: '验证' }).click()
  await page.getByText('团队空间').waitFor()

  step('管理后台：概览')
  await openSettings('概览')
  await page.locator('.stats .stat').first().waitFor()
  assert.ok((await page.locator('.stat').count()) >= 8)
  await shot(page, 'p6-admin-overview')

  step('管理后台：授权')
  await page.locator('.tabs').getByRole('button', { name: '授权', exact: true }).click()
  await page.locator('.license-card').waitFor()
  await page.getByPlaceholder('WM1.…').fill('WM1.forged.signature')
  await page.getByRole('button', { name: '导入', exact: true }).click()
  await page.locator('.license .form-actions .muted').filter({ hasText: /公钥|签名|格式/ }).waitFor()
  await shot(page, 'p6-admin-license')

  step('安全与合规：开启水印、强制双因素')
  await page.locator('.tabs').getByRole('button', { name: '安全与合规' }).click()
  await page.getByLabel('在所有页面上显示访问者水印').check()
  await page.getByLabel('双因素认证').selectOption('all')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await page.locator('.compliance .form-actions').getByText('已保存').waitFor()
  await shot(page, 'p6-admin-compliance')
  await closeModal()
  await page.reload()
  await page.getByTestId('watermark').waitFor()

  step('新成员首次登录被要求启用双因素')
  const memberEmail = `mfa-${SUFFIX}@weimian.local`
  const created = await api('POST', '/api/users', { email: memberEmail, name: `新同事${SUFFIX}`, password: 'Welcome-2026x', role: 'member' })
  assert.equal(created.status, 201, JSON.stringify(created.body))
  const ctx4 = await browser.newContext(ctxOpts)
  const p4 = await ctx4.newPage()
  await p4.goto(BASE)
  await loginForm(p4, memberEmail, 'Welcome-2026x')
  await p4.getByRole('heading', { name: '请启用双因素认证' }).waitFor()
  await shot(p4, 'p6-mfa-required')
  await p4.getByRole('button', { name: '启用双因素认证' }).click()
  const s4 = (await p4.locator('.mfa-secret').innerText()).replace(/\s/g, '')
  await p4.getByLabel(/6 位验证码/).fill(totp(s4))
  await p4.getByRole('button', { name: '启用', exact: true }).click()
  await p4.getByRole('button', { name: '我已保存' }).click()
  await p4.getByRole('heading', { name: '请启用双因素认证' }).waitFor({ state: 'detached' })
  await p4.getByText('团队空间').waitFor()

  step('管理员强制下线该成员')
  await openSettings('成员管理')
  const row = page.locator('.list-row').filter({ hasText: memberEmail })
  await row.locator('select.more-actions').selectOption('revoke')
  await page.waitForTimeout(500)
  assert.equal((await api('GET', '/api/auth/me', undefined, p4)).status, 401, '成员已被强制下线')
  await closeModal()
  await ctx4.close()

  step('对外分享：创建带密码的链接')
  const pg = (await api('POST', '/api/pages', { title: `产品白皮书${SUFFIX}`, private: true, markdown: '# 概述\n\n位面是企业知识协作平台，公式 $E=mc^2$。\n\n- 安全\n- 协作' })).body
  await page.goto(`${BASE}/p/${pg.id}`)
  await page.getByRole('button', { name: '共享', exact: true }).click()
  await page.getByRole('button', { name: '创建链接' }).click()
  await page.getByPlaceholder('外部访问者需输入').fill('Open-2026')
  await shot(page, 'p6-share-create')
  await page.getByRole('button', { name: '创建并复制链接' }).click()
  const url = await page.locator('.share-url').first().innerText()
  assert.ok(url.includes('/s/'))
  await shot(page, 'p6-share-dialog')
  await closeModal()

  step('外部访问者：输入密码后只读查看')
  const anon = await browser.newContext(ctxOpts)
  const pa = await anon.newPage()
  pa.on('pageerror', (e) => errors.push(e.message))
  await pa.goto(url)
  await pa.getByRole('heading', { name: '此页面需要访问密码' }).waitFor()
  await pa.getByLabel('访问密码').fill('wrong')
  await pa.getByRole('button', { name: '查看' }).click()
  await pa.locator('.form-error').waitFor()
  await pa.getByLabel('访问密码').fill('Open-2026')
  await pa.getByRole('button', { name: '查看' }).click()
  await pa.getByRole('heading', { name: `产品白皮书${SUFFIX}` }).waitFor()
  await pa.locator('.share-article .katex').first().waitFor()
  assert.equal(await pa.locator('.ProseMirror').count(), 0, '外部页面只读')
  // 组织设置在各接口进程中缓存 2 秒
  for (let i = 0; i < 12 && !(await pa.getByTestId('watermark').count()); i++) {
    await pa.waitForTimeout(1500)
    await pa.reload()
    await pa.getByRole('heading', { name: `产品白皮书${SUFFIX}` }).waitFor()
  }
  assert.equal(await pa.getByTestId('watermark').count(), 1, '外部页面同样带水印')
  await shot(pa, 'p6-share-public')

  step('撤销后链接失效')
  const links = (await api('GET', `/api/pages/${pg.id}/shares`)).body
  assert.ok(links[0].view_count >= 1)
  assert.equal((await api('DELETE', `/api/shares/${links[0].id}`)).status, 204)
  await pa.reload()
  await pa.getByText('链接不存在、已过期或已被撤销').waitFor()
  await anon.close()

  step('审计日志记录了安全事件')
  const audit = (await api('GET', '/api/audit-logs?limit=200')).body.items.map((r) => r.action)
  for (const a of ['mfa.enable', 'session.revoke_all', 'settings.update', 'user.revoke_sessions', 'share.create', 'share.view', 'share.revoke']) {
    assert.ok(audit.includes(a), `审计日志包含 ${a}`)
  }

  assert.deepEqual(errors, [])
  console.log('✓ 第六阶段端到端测试通过')
} catch (err) {
  await shot(page, 'p6-failure')
  console.error(err)
  process.exitCode = 1
} finally {
  // 恢复环境：关闭水印与强制双因素，关闭管理员的双因素认证
  try {
    await api('PUT', '/api/admin/settings', { watermark_enabled: false, mfa_required: 'none' })
    if (secret) await api('POST', '/api/auth/2fa/disable', { password: ADMIN.password, code: totp(secret) })
  } catch (e) {
    console.error('清理失败', e)
  }
  await browser.close()
}
