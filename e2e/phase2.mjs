// 第二阶段端到端测试：数据库多视图、记录页面、权限共享、评论通知、历史版本、模板、导入导出。
//
//   BASE_URL=https://localhost:8443 IGNORE_HTTPS_ERRORS=1 ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase2.mjs
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'

const BASE = process.env.BASE_URL ?? 'http://localhost'
const ADMIN = { email: process.env.ADMIN_EMAIL ?? 'admin@example.com', password: process.env.ADMIN_PASSWORD ?? '' }
const OUT = process.env.OUT_DIR ?? 'test-results'
const SHOTS = process.env.SHOTS_DIR
const SUFFIX = Date.now().toString(36)
const MEMBER = { email: `p2-${SUFFIX}@weimian.local`, name: `同事${SUFFIX.slice(-3)}`, password: 'Member-pass-123' }
mkdirSync(OUT, { recursive: true })
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

const step = (name) => console.log(`• ${name}`)
const shot = async (page, name) => SHOTS && page.screenshot({ path: `${SHOTS}/${name}.png` })

async function login(browser, creds) {
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: SHOTS ? 2 : 1,
    ignoreHTTPSErrors: !!process.env.IGNORE_HTTPS_ERRORS,
    acceptDownloads: true,
  })
  const page = await ctx.newPage()
  page.on('dialog', (d) => d.accept(d.type() === 'prompt' ? d.defaultValue() : undefined))
  await page.goto(BASE)
  await page.getByLabel('邮箱').fill(creds.email)
  await page.getByLabel('密码').fill(creds.password)
  await page.getByRole('button', { name: '登录' }).click()
  await page.getByText('团队空间').waitFor()
  return page
}

const api = async (page, method, path, data) => {
  const token = await page.evaluate(() => localStorage.getItem('weimian.token'))
  const resp = await page.request.fetch(`${BASE}${path}`, { method, headers: { Authorization: `Bearer ${token}` }, data })
  return { status: resp.status(), body: resp.headers()['content-type']?.includes('json') ? await resp.json() : await resp.body() }
}

// 等待跳转到一个新的页面地址（不同于当前地址）
const waitNewPage = async (page, before) => {
  await page.waitForURL((u) => /\/p\//.test(u.pathname) && u.toString() !== before)
  return page.url()
}

const browser = await chromium.launch()
try {
  const a = await login(browser, ADMIN)
  const created = await api(a, 'POST', '/api/users', { ...MEMBER, role: 'member' })
  assert.equal(created.status, 201)
  const memberId = created.body.id

  step('从模板新建「任务看板」数据库，默认看板视图')
  await a.getByRole('button', { name: '🧩 从模板新建' }).click()
  await a.locator('.template-card', { hasText: '任务看板' }).click()
  await a.waitForURL(/\/p\//)
  const dbUrl = a.url()
  const dbId = dbUrl.split('/p/')[1]
  await a.locator('.db-board .db-column').first().waitFor()
  assert.equal(await a.locator('.db-card').count(), 3)
  await a.locator('.page-title').fill(`迭代任务 ${SUFFIX}`)
  await shot(a, 'board')

  step('看板拖动卡片改变状态')
  const todo = a.locator('.db-column', { hasText: '待处理' })
  const doing = a.locator('.db-column', { hasText: '进行中' })
  const card = todo.locator('.db-card', { hasText: '联调测试' })
  await card.dragTo(doing)
  await doing.locator('.db-card', { hasText: '联调测试' }).waitFor()
  await a.waitForTimeout(500)
  let db = (await api(a, 'GET', `/api/databases/${dbId}`)).body
  const statusProp = db.schema.properties.find((p) => p.name === '状态')
  const doingId = statusProp.options.find((o) => o.name === '进行中').id
  assert.equal(db.rows.find((r) => r.title === '联调测试').properties[statusProp.id], doingId)

  step('切换到表格视图，新建记录并编辑单元格')
  await a.locator('.db-tabs button', { hasText: '全部任务' }).click()
  await a.locator('.db-table').waitFor()
  await a.locator('.db-add-row').click()
  await a.waitForTimeout(400)
  const lastRow = a.locator('.db-table tbody tr').last()
  await lastRow.locator('td.title-cell .cell').click()
  await a.keyboard.type('编写上线文档')
  await a.keyboard.press('Enter')
  await a.locator('.db-table .cell-title', { hasText: '编写上线文档' }).waitFor()
  // 设置优先级（单选），并新建一个选项
  const priCol = (await a.locator('.db-table thead th').allInnerTexts()).findIndex((t) => t.includes('优先级'))
  await lastRow.locator('td').nth(priCol).locator('.cell').click()
  await a.locator('.select-editor input').fill('紧急')
  await a.keyboard.press('Enter')
  await lastRow.locator('.opt', { hasText: '紧急' }).waitFor()
  await shot(a, 'table')

  step('添加公式字段并计算')
  await a.locator('.db-table th.add-col button').click()
  await a.waitForTimeout(500)
  await a.locator('.db-table thead th', { hasText: /^.?字段 \d/ }).last().click()
  await a.locator('.prop-editor .pop-search').fill('紧急度')
  await a.locator('.prop-editor select').first().selectOption('formula')
  await a.locator('.prop-formula textarea').fill('if(prop("优先级") == "紧急", "🔥 " + prop("任务"), "-")')
  await a.mouse.click(5, 5)
  await a.locator('.db-table td', { hasText: '🔥 编写上线文档' }).waitFor()

  step('筛选：只看「进行中」')
  await a.locator('.db-tools button', { hasText: '筛选' }).click()
  await a.locator('.rule-editor button', { hasText: '添加筛选条件' }).click()
  await a.locator('.rule select').first().selectOption({ label: '状态' })
  await a.locator('.rule select').nth(2).selectOption({ label: '进行中' })
  await a.mouse.click(5, 5)
  await a.waitForTimeout(300)
  const filtered = await a.locator('.db-table tbody .cell-title').allInnerTexts()
  assert.deepEqual(filtered.sort(), ['完成设计稿', '联调测试'].sort())
  await a.locator('.db-tools button', { hasText: '筛选' }).click()
  await a.locator('.rule .icon-btn').click()
  await a.mouse.click(5, 5)

  step('日历视图显示带日期的记录')
  db = (await api(a, 'GET', `/api/databases/${dbId}`)).body
  const dueProp = db.schema.properties.find((p) => p.name === '截止日期')
  const today = new Date()
  const ymd = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-15`
  await api(a, 'PATCH', `/api/rows/${db.rows[0].id}`, { properties: { [dueProp.id]: ymd } })
  await a.locator('.db-tabs button', { hasText: '日历' }).click()
  await a.locator('.cal-item', { hasText: db.rows[0].title }).waitFor({ timeout: 10000 })
  await shot(a, 'calendar')

  step('打开记录页面：字段面板 + 正文协同编辑')
  await a.locator('.cal-item', { hasText: db.rows[0].title }).click()
  await a.locator('.row-props').waitFor()
  await a.locator('.row-prop', { hasText: '状态' }).waitFor()
  await a.locator('.prose').click()
  await a.keyboard.type('记录正文：验收标准')
  await a.locator('.sync-connected').waitFor()
  await shot(a, 'row-page')
  await a.goBack()

  step('新建私人页面，其他成员看不到')
  const b = await login(browser, MEMBER)
  await a.locator('.section-title', { hasText: '私人' }).hover()
  await a.locator('.section-title', { hasText: '私人' }).locator('button').click()
  const beforePriv = a.url()
  await a.locator('.new-menu button', { hasText: '空白页面' }).click()
  const privUrl = await waitNewPage(a, beforePriv)
  const privId = privUrl.split('/p/')[1]
  await a.locator('.page-title').fill(`私人笔记 ${SUFFIX}`)
  await a.locator('.prose').click()
  await a.keyboard.type('只有我能看到')
  await a.locator('.sync-connected').waitFor()
  await a.waitForTimeout(2500)
  await b.goto(privUrl)
  await b.getByText('页面不存在或无权访问').waitFor()

  step('共享给同事（可查看），同事收到通知且只能阅读')
  await a.getByRole('button', { name: '共享' }).click()
  await a.locator('.share-add select').selectOption(`user:${memberId}`)
  await a.locator('.share-add button').click()
  await a.locator('.share-list .list-row', { hasText: MEMBER.name }).locator('select').selectOption('view')
  await shot(a, 'share')
  await a.locator('.modal .btn.primary', { hasText: '保存' }).click()
  await a.locator('.modal .btn.primary:disabled').waitFor()
  await a.keyboard.press('Escape')
  await b.reload()
  await b.locator('.sidebar .badge').waitFor({ timeout: 10000 })
  await b.locator('.sidebar-actions button', { hasText: '通知' }).click()
  await b.locator('.notification', { hasText: '与你共享了页面' }).click()
  await b.waitForURL(privUrl)
  await b.locator('.prose', { hasText: '只有我能看到' }).waitFor()
  await b.locator('.readonly-tag', { hasText: '可查看' }).waitFor()
  assert.equal(await b.locator('.prose').getAttribute('contenteditable'), 'false')
  assert.equal(await b.locator('.page-title').getAttribute('readonly'), '')

  step('改为可评论：同事 @提及管理员发表评论，管理员收到通知')
  await api(a, 'PUT', `/api/pages/${privId}/sharing`, {
    mode: 'custom',
    entries: [{ subject_type: 'user', subject_id: memberId, level: 'comment' }],
  })
  await b.reload()
  await b.locator('.page-bar .icon-btn[title="评论"]').click()
  const adminName = (await api(a, 'GET', '/api/auth/me')).body.name
  await b.locator('.composer textarea').first().fill('')
  await b.locator('.composer textarea').first().type(`请确认一下 @${adminName.slice(0, 1)}`)
  await b.locator('.mention-list button').first().click()
  await b.locator('.composer textarea').first().type('谢谢')
  await b.locator('.composer .btn.primary').first().click()
  await b.locator('.thread .comment-body', { hasText: '谢谢' }).waitFor()
  await shot(b, 'comments')
  const notes = (await api(a, 'GET', '/api/notifications')).body
  assert.equal(notes[0].type, 'mention')

  step('历史版本：手动保存、修改、恢复')
  await a.reload()
  await a.locator('.prose', { hasText: '只有我能看到' }).waitFor()
  await a.locator('.page-bar .icon-btn[title="更多"]').click()
  await a.locator('.page-menu button', { hasText: '历史版本' }).click()
  await a.locator('.history-list button', { hasText: '保存当前版本' }).click()
  await a.locator('.history-item').first().waitFor()
  await a.keyboard.press('Escape')
  await a.locator('.prose').click()
  await a.keyboard.press('Control+A')
  await a.keyboard.type('被改坏的内容')
  await a.waitForTimeout(2500)
  await a.locator('.page-bar .icon-btn[title="更多"]').click()
  await a.locator('.page-menu button', { hasText: '历史版本' }).click()
  await a.locator('.history-item', { hasText: '手动保存' }).click()
  await a.locator('.history-preview', { hasText: '只有我能看到' }).waitFor()
  await shot(a, 'history')
  await a.getByRole('button', { name: '恢复到此版本' }).click()
  await a.locator('.prose', { hasText: '只有我能看到' }).waitFor({ timeout: 10000 })
  // 同事的页面也实时更新
  await b.locator('.prose', { hasText: '只有我能看到' }).waitFor({ timeout: 10000 })
  assert.equal(await a.locator('.prose', { hasText: '被改坏的内容' }).count(), 0)

  step('导出 Markdown / Word，再导入 Word')
  const [md] = await Promise.all([a.waitForEvent('download'), (async () => {
    await a.locator('.page-bar .icon-btn[title="更多"]').click()
    await a.locator('.page-menu button', { hasText: '导出 Markdown' }).click()
  })()])
  const mdText = (await (await md.createReadStream()).toArray()).join('')
  assert.ok(mdText.includes('只有我能看到'), mdText)
  const [docx] = await Promise.all([a.waitForEvent('download'), (async () => {
    await a.locator('.page-bar .icon-btn[title="更多"]').click()
    await a.locator('.page-menu button', { hasText: '导出 Word' }).click()
  })()])
  const docxPath = `${OUT}/export.docx`
  await docx.saveAs(docxPath)
  await a.goto(BASE)
  await a.getByRole('button', { name: '⇪ 导入' }).click()
  await a.locator('.modal input[type=file]').setInputFiles(docxPath)
  await a.waitForURL(/\/p\//)
  await a.locator('.prose', { hasText: '只有我能看到' }).waitFor()

  step('导入 CSV 为数据库')
  // 用内存中的文件（中文文件名）：本地路径含中文时 Playwright 不会触发 change 事件
  const csv = Buffer.from('\ufeff姓名,部门,工号,入职日期\n张三,研发部,1001,2024-01-05\n李四,研发部,1002,2023-07-01\n王五,市场部,1003,2022-03-15\n')
  await a.goto(BASE)
  await a.getByRole('button', { name: '⇪ 导入' }).click()
  await a.locator('.modal input[type=file]').setInputFiles({ name: '人员.csv', mimeType: 'text/csv', buffer: csv })
  await a.waitForURL(/\/p\//)
  await a.locator('.db-table .cell-title', { hasText: '王五' }).waitFor()
  await a.locator('.db-table .opt', { hasText: '研发部' }).first().waitFor()

  step('另一位成员修改数据库后自动刷新')
  await a.goto(dbUrl)
  await a.locator('.db-tabs button', { hasText: '全部任务' }).click()
  await api(b, 'POST', `/api/databases/${dbId}/rows`, { title: `同事新建 ${SUFFIX}` })
  await a.locator('.db-table .cell-title', { hasText: `同事新建 ${SUFFIX}` }).waitFor({ timeout: 10000 })

  console.log('\n全部通过 ✓')
} catch (err) {
  for (const [i, ctx] of browser.contexts().entries()) {
    for (const p of ctx.pages()) await p.screenshot({ path: `${OUT}/phase2-fail-${i}.png` }).catch(() => {})
  }
  throw err
} finally {
  await browser.close()
}
