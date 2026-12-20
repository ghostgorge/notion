# 位面

面向企业内网的知识协作平台：块编辑器 + 多人实时协同 + 页面树，可在不联网的 Linux 服务器上用 Docker 一键部署。

![编辑器](docs/images/editor.png)

| 「/」命令插入块 | 全文搜索（Ctrl + K） |
|---|---|
| ![命令菜单](docs/images/slash-menu.png) | ![搜索](docs/images/search.png) |

## 文档

| 文档 | 内容 |
|---|---|
| [产品手册](docs/产品手册.md) | 产品定位、功能全景、典型场景、系统架构，以及每项功能的实现原理 |
| [使用手册](docs/使用手册.md) | 日常使用、管理员操作、部署与运维、开放接口与集成 |
| [改进建议](docs/改进建议.md) | 当前版本的不足与后续规划（按优先级） |
| [商业化路线图](docs/商业化路线图.md) | 对标 Confluence / Notion 企业版 / 飞书 / 语雀 / 钉钉的采购评审清单、差距、版本与定价建议、交付服务 |

## 当前进度

六个阶段均已完成。

| 阶段 | 内容 | 状态 |
|---|---|---|
| 第一阶段 | 账号登录、页面树、块编辑器、实时协同、文件上传、全文搜索、Docker 部署、大模型接口预留 | ✅ 已完成 |
| 第二阶段 | 数据库与多视图（表格/看板/日历/画廊/列表）、页面级权限与团队、评论与通知、历史版本、模板、导入导出 | ✅ 已完成 |
| 第三阶段 | 多模态解析（OCR / 语音转文字）、自动化规则、API / Webhook、LDAP / SSO、审计日志 | ✅ 已完成 |
| 第四阶段 | 内网大模型应用（知识问答、写作助手）、语义检索 | ✅ 已完成 |
| 第五阶段 | 借鉴 Typora / Obsidian：双向链接与反向链接、标签、关系图谱、每日笔记、命令面板、数学公式与 Mermaid、源码模式、大纲、专注 / 打字机模式、深色主题、Markdown 库（zip）导入导出 | ✅ 已完成 |
| 第六阶段 | 商业化基础：登录锁定、密码策略、双因素认证、会话吊销、安全响应头、防泄密水印、对外分享链接、授权许可与座席、管理后台概览、Prometheus / Grafana 监控告警、JSON 日志、时间点恢复、搜索索引、CI | ✅ 已完成 |

### 第一阶段功能

- **账号**：管理员开通账号、设置角色（管理员 / 成员）、停用、重置密码；用户可修改姓名和密码。首次启动按配置自动创建管理员。
- **页面树**：无限层级；拖拽调整顺序或移到其他页面下；收藏；页面图标；面包屑导航。
- **回收站**：删除的页面连同子页面一起进入回收站，可整体恢复或彻底删除（仅创建者或管理员）。父页面已不在时恢复到顶层。
- **块编辑器**：正文、一至三级标题、待办、有序/无序列表、引用、代码块、表格（可调列宽）、分割线、图片、附件。支持 `/` 命令菜单、Markdown 快捷输入（如 `# `、`- `、`[] `）、选中文字后的格式工具条（加粗、斜体、下划线、删除线、行内代码、高亮、链接），以及按住左侧手柄拖动块。
- **实时协同**：多人同时编辑同一页面，实时显示他人光标、姓名和在线头像。基于 CRDT（Yjs），同时输入不会冲突或丢字；断网后自动重连，离线期间的修改会自动合并。
- **文件**：粘贴、拖入或用 `/图片`、`/附件` 上传；图片、视频、音频、PDF 可在线预览，其他类型以附件下载。单个文件默认上限 200 MB。
- **搜索**：按标题与正文全文搜索，结果高亮显示命中片段。
- **大模型接口（预留）**：兼容 OpenAI 协议，可对接 vLLM、Ollama、Xinference 等内网模型服务。已提供对话（含流式输出）和页面摘要接口，默认关闭，开启后页面菜单会出现「AI 生成摘要」。

### 第二阶段功能

- **数据库**：在页面树中新建「数据库」，每条记录本身也是一个可协同编辑的页面。
  - 字段类型：标题、文本、数字（数字 / 百分比 / 金额）、单选、多选（带颜色）、日期（可含时间）、成员、复选框、链接、关联（指向另一个数据库）、汇总（对关联记录计数 / 求和 / 平均 / 最大 / 最小 / 显示原值）、公式，以及创建时间、更新时间、创建人。
  - 视图：表格（可调列宽、拖动排序）、看板（按单选 / 多选 / 成员 / 复选框分组，拖动卡片即改值）、日历（拖动改日期）、画廊、列表。每个视图独立保存筛选、排序、分组和显示的字段。
  - 公式示例：`if(prop("优先级") == "紧急", "🔥", "")`、`dateBetween(prop("截止日期"), now(), "days")`，支持四则运算、比较、`if / concat / round / contains / dateAdd / formatDate` 等函数。
  - 多人同时使用时自动刷新（每 4 秒检查一次变化）。
  - 导出 Excel / CSV。
- **权限**：
  - 五个级别：可查看 < 可评论 < 可编辑 < 完全控制（可管理共享、彻底删除）。管理员拥有全部页面的完全控制权。
  - 页面默认沿用上级页面的权限；顶层页面使用全员默认权限（`DEFAULT_PAGE_LEVEL`，默认「可编辑」）。
  - 任意页面可「单独设置」，按全体成员 / 指定成员 / 团队授权，子页面随之继承。
  - 「私人」分组中的页面仅自己可见；单独分享给你、而上级页面你看不到的页面显示在「与我共享」中。
  - 页面树、搜索、附件下载、导出、AI 接口和实时协同都按权限过滤；只有查看 / 评论权限的人打开页面时编辑器为只读，服务端也会拒绝他们的修改。
  - 团队（成员分组）由管理员在「设置 → 团队」中维护。
- **评论与通知**：页面右侧评论栏，支持回复、`@` 提及成员、标记解决。被提及、讨论有新回复、有人与你共享页面时，左侧「通知」显示未读数。
- **历史版本**：编辑过程中每 10 分钟、以及所有人离开页面时自动保存版本（内容未变化不重复保存），也可手动保存。可预览任一版本并恢复；恢复前会自动备份当前内容，正在编辑的人会实时看到恢复后的内容。每个页面保留最近 200 个自动版本，手动保存的版本不会被清理。
- **模板**：内置会议纪要、周报、项目计划、需求文档、新员工入职指南，以及任务看板、项目进度表两个数据库模板。任意页面可「设为模板」，供全员复用。
- **导入导出**：
  - 导入 Markdown、Word（.docx，含图片）、HTML、纯文本为文档。
  - 导入 CSV / Excel 为数据库，自动识别数字、日期、是/否、链接、单选、多选等字段类型；支持 UTF-8 与 GBK 编码的 CSV。
  - 文档可导出为 Markdown、Word、HTML（图片内嵌），或用浏览器打印为 PDF。
- **开放接口**：`POST /api/pages` 可直接用 Markdown 或 JSON 内容创建页面；接口服务通过协同服务写入内容，正在编辑的人会实时看到。

| 数据库看板 | 共享与权限 |
|---|---|
| ![看板](docs/images/board.png) | ![共享](docs/images/share.png) |

| 评论与 @提及 | 历史版本 |
|---|---|
| ![评论](docs/images/comments.png) | ![历史版本](docs/images/history.png) |

### 第三阶段功能

- **附件解析（多模态）**：上传到页面的文件由后台 worker 服务自动处理，结果可在页面右上角 📎「附件与识别结果」中查看、复制或一键插入正文，并纳入全文搜索（搜索结果会标出命中的附件）。
  - 文本 / Markdown / CSV / JSON（自动识别 UTF-8 与 GBK 编码）、Word、Excel、PowerPoint（含表格与备注）：提取全部文字。
  - PDF：读取文字层；扫描版（几乎没有文字）自动转成图片做 OCR，最多识别 `OCR_MAX_PAGES` 页。生成首页缩略图。
  - 图片：Tesseract 识别中英文（`chi_sim+eng`），并生成缩略图。
  - 音频 / 视频：ffmpeg 转成 16kHz 单声道后调用内网语音识别服务（OpenAI 兼容的 `/audio/transcriptions`，如 Whisper、FunASR、Xinference），视频另截取封面。默认关闭，配置 `ASR_*` 后启用。
  - 处理失败会按 30 秒、60 秒……自动重试 3 次，也可手动「重新解析」。
- **数据库自动化**：数据库工具栏「⚡ 自动化」。
  - 触发：新建记录时；某个字段被修改时（可限定「变为某个值」）。
  - 条件：等于 / 不等于 / 包含 / 为空 / 大于 / 小于 / 已勾选等，全部满足才执行。
  - 动作：修改字段（可填「当天日期」「当前时间」「触发人」）、通知指定成员或某个成员字段中的人、推送到外部系统。
  - 由后台执行，自动化自己产生的修改不会再次触发自动化，不会出现死循环。显示运行次数与最近一次错误。
- **开放接口**：
  - 接口文档：`/api/docs`（OpenAPI）。
  - 个人 API 令牌（设置 → API 令牌）：只读或读写、可设有效期、随时吊销；令牌拥有与本人相同的页面权限，不能用来创建令牌或做管理操作。数据库只保存令牌的 SHA-256 摘要。
  - 正文读写：`GET /api/pages/{id}/content?format=markdown|html|text|json`，`POST /api/pages/{id}/content`（Markdown / HTML / 文本，追加或替换），正在编辑的人会实时看到变化。
- **Webhook**（设置 → Webhook，管理员）：订阅页面、记录、评论的新建 / 更新 / 删除以及附件解析完成事件，可限定某个页面及其子页面。请求带 `X-Weimian-Signature: sha256=HMAC(密钥, 时间戳.请求体)` 签名，失败自动重试 5 次，可查看推送记录并手动重新推送。可用 `WEBHOOK_ALLOWED_PREFIXES` 限制只能推送到指定的内网系统。正文编辑按「编辑结束或每 10 分钟」的节奏发送 `page.updated`，而不是每次按键。
- **企业账号登录**：
  - LDAP / Active Directory：登录框可输入域账号或邮箱，首次登录自动建档；可按 `memberOf` 自动同步团队。本地账号（如初始管理员）继续使用本地密码。
  - OIDC 单点登录（Keycloak、Authing、IDaaS 等）：登录页显示「企业统一登录」按钮，使用授权码 + PKCE 流程；可限制邮箱域名，可选择是否自动开通账号。
- **审计日志**（设置 → 审计日志，管理员）：记录登录 / 登录失败、修改密码、成员与团队变更、修改共享、导出页面与数据库、下载附件、彻底删除、令牌与 Webhook 变更等，含 IP 与客户端。可按操作、关键词、日期筛选并导出 CSV，默认保留 365 天。

| 附件与识别结果 | 自动化 |
|---|---|
| ![附件](docs/images/attachments.png) | ![自动化](docs/images/automation-editor.png) |

| Webhook 推送记录 | 审计日志 |
|---|---|
| ![Webhook](docs/images/webhooks.png) | ![审计日志](docs/images/audit.png) |

### 第四阶段功能

全部对接内网自行部署的模型，数据不出内网。大模型与向量模型都使用 OpenAI 兼容接口（vLLM、Ollama、Xinference、LocalAI 等），两者可以分开部署。

- **语义检索**：页面标题、正文、数据库记录（含字段值）和附件识别出的文字按段切块（默认 600 字、重叠 80 字），由 worker 调用向量模型（推荐 `bge-m3`）生成向量，存入 PostgreSQL 的 pgvector 扩展（HNSW 索引）。
  - 搜索（Ctrl + K）同时做关键词检索和语义检索，用 RRF 算法合并排序；只靠语义命中的结果标为「语义相关」，例如搜「差旅开销」能找到《出差管理办法》。
  - 编辑后约 5 秒更新索引，内容没变的段落不会重复计算向量。后台每 5 分钟巡检一次，补齐遗漏或失败的索引；页面删除后索引自动清理。
  - 向量服务不可用时自动退回关键词检索，不影响使用。
- **知识问答**（侧边栏「✨ 知识问答」，或页面菜单「就本页及子页面提问」）：
  - 在当前用户**有权查看**的页面、数据库记录和附件中检索相关片段，再交给大模型作答。回答逐字流式显示，关键结论后标注 [1]、[2] 引用编号，点击即可跳到出处。
  - 支持多轮追问（如「那年假呢？」会结合上一个问题检索）；可限定只在某个页面及其子页面中提问。
  - 检索不到资料时直接告知「知识库中没有找到相关内容」，不调用大模型，避免编造。
- **写作助手**（编辑器内）：
  - 选中文字后点浮动工具栏的「✨ AI」：润色、纠正错别字、缩写、扩写、总结、中英互译，或输入自定义要求（如「改成正式的通知语气」）。
  - 在空行输入「/AI」：续写、生成大纲、总结上文，或按要求生成内容（如「写一份项目启动会议程」）。
  - 结果先在面板中预览，可以替换选中内容、插入到下方、重新生成或复制；插入的内容保留标题、列表、表格等格式，并实时同步给其他协作者。
- **运维**：更换向量模型或维度后执行 `docker compose exec api python -m app.cli reindex --reset` 重建索引（后台进行，期间关键词检索照常可用）。

| 知识问答（带引用） | 写作助手 |
|---|---|
| ![知识问答](docs/images/ask.png) | ![写作助手](docs/images/ai-writer.png) |

![语义检索](docs/images/search-semantic.png)

### 第五阶段功能

参考两款口碑很好的 Markdown 写作工具，**只借鉴理念，界面与交互按位面自身风格实现**，并补上企业场景必需的权限与协同：

| 借鉴来源 | 好在哪里 | 位面的做法 |
|---|---|---|
| Obsidian：双向链接 | 笔记之间互相引用，形成网状知识 | 输入 `[[` 搜索并链接页面；链接存的是页面 ID，**改名后自动显示新标题**；保存时服务端抽取链接关系入库 |
| Obsidian：反向链接 / 未链接提及 | 不用手动维护「相关文档」 | 页面底部列出「哪些页面链接到这里」及上下文；另列出「提到了本页标题但还没链接」的页面 |
| Obsidian：标签 | 跨目录的轻量分类 | 输入 `#名称` 加空格即成标签，支持 `#项目/研发` 层级；标签页按树形浏览；搜索框输入 `#报销` 直接按标签筛选 |
| Obsidian：关系图谱 | 一眼看出知识结构与孤岛 | 全局图谱与以当前页为中心的局部图谱（1～3 层），可显示标签节点、隐藏孤立页面、筛选、缩放拖动 |
| Obsidian：每日笔记 / 命令面板 | 低门槛的记录习惯；键盘完成一切 | 「今日笔记」（Alt + D）在私人「每日笔记」目录下按日期建页；命令面板（Ctrl + Shift + P）可搜索执行 30 多个命令 |
| Obsidian：Markdown 文件夹即知识库 | 数据可携带、不被锁定 | 任意页面（含子页面、数据库、附件）一键导出为 Markdown 库 zip（带 frontmatter、`[[链接]]`、附件目录），可直接用 Obsidian 等工具打开；也能把这种 zip 导回位面，还原目录、链接、标签和图片 |
| Typora：所见即所得 + 源码随时可见 | 既不用看符号，又不失去对格式的掌控 | 「源码模式」（Ctrl + /）整页以 Markdown 查看编辑；粘贴 Markdown 文本自动转成格式（与导入共用同一套解析规则） |
| Typora：公式与图表 | 技术文档常用 | `$…$` 行内公式、`$$` 公式块（KaTeX 渲染，带实时预览的编辑框）；代码块可选语言，选「Mermaid 图表」实时渲染流程图、时序图、甘特图 |
| Typora：大纲、字数、专注与打字机模式 | 长文写作的沉浸感 | 右侧大纲随滚动高亮当前章节；右下角字数与阅读时间；专注模式（F8）隐藏侧栏并淡化其他段落；打字机模式（F9）让当前行保持在屏幕中部 |
| Typora：主题 | 长时间阅读舒适 | 浅色 / 深色 / 跟随系统，正文宽度、字体（黑体 / 宋体）、字号可调，保存在本机 |

企业化补充：反向链接、图谱、标签、链接候选、悬停预览**全部按当前用户的权限过滤**，看不到的页面不会以任何形式出现；所有能力都基于实时协同文档，多人同时编辑时链接与标签同样实时同步。

| 双向链接、标签、公式与 Mermaid | 反向链接 |
|---|---|
| ![编辑器](docs/images/p5-editor.png) | ![反向链接](docs/images/p5-backlinks.png) |

| 关系图谱 | 标签 |
|---|---|
| ![关系图谱](docs/images/p5-graph.png) | ![标签](docs/images/p5-tags.png) |

| 命令面板 | 源码模式 |
|---|---|
| ![命令面板](docs/images/p5-palette.png) | ![源码模式](docs/images/p5-source.png) |

| 悬停预览 | 深色主题 |
|---|---|
| ![悬停预览](docs/images/p5-hover-preview.png) | ![深色主题](docs/images/p5-dark.png) |

### 第六阶段功能

对照企业采购时的安全、合规、运维与授权评审项补齐商业化基础（完整对照见[商业化路线图](docs/商业化路线图.md)）：

| 方面 | 能力 |
|---|---|
| 登录安全 | 按账号、来源 IP 分别计数的失败锁定（伪造 `X-Forwarded-For` 无法绕过）；可配置的密码策略与有效期；TOTP 双因素认证（兼容企业微信 / 钉钉 / 飞书动态口令及常见验证器），一次性恢复码；组织可要求管理员或全员启用 |
| 会话管理 | 令牌版本机制：修改密码、「退出所有设备」、管理员强制下线、重置双因素后旧令牌立即失效，已打开的协同连接 30 秒内断开 |
| 防泄密 | 管理员开启后全站平铺访问者水印（姓名 / 邮箱 / 日期，模板可配）；严格的内容安全策略（CSP）、HSTS 等安全响应头 |
| 对外分享 | 只读链接，可设有效期、访问密码、是否含子页面、是否允许下载；范围外链接不泄露；访问计数与审计；组织可关闭、限制有效期、强制密码，管理员集中撤销 |
| 授权与座席 | Ed25519 离线验签的授权许可（客户、版本、座席、到期），新建 / 启用 / 单点登录开通时检查座席，到期提醒；厂商签发命令行 `python -m app.license` |
| 管理后台 | 概览（账号与座席、7 天活跃、双因素覆盖、锁定账号、内容与存储、对外分享、任务队列、14 天活跃趋势）、安全与合规、授权；成员「强制下线 / 重置双因素 / 解除锁定」 |
| 可观测 | 接口、协同、后台任务的 Prometheus 指标；`docker-compose.monitoring.yml` 一键启动 Prometheus + Grafana + PostgreSQL 导出器，自带看板与 9 条告警规则；`LOG_FORMAT=json` |
| 数据保护 | `docker-compose.pitr.yml` WAL 持续归档 + `pitr-basebackup.sh` / `pitr-restore.sh`，可恢复到任意时刻 |
| 性能与工程 | `pg_trgm` 三元组索引覆盖全部关键词搜索；GitHub Actions：后端测试、迁移往返、前端构建、镜像构建、Nginx 配置检查 |

| 双因素认证 | 两步登录 |
|---|---|
| ![双因素认证](docs/images/p6-mfa-setup.png) | ![两步登录](docs/images/p6-login-otp.png) |

| 管理后台概览 | 安全与合规 |
|---|---|
| ![概览](docs/images/p6-admin-overview.png) | ![安全与合规](docs/images/p6-admin-compliance.png) |

| 对外分享 | 外部访问者看到的页面（带水印） |
|---|---|
| ![对外分享](docs/images/p6-share-dialog.png) | ![外部页面](docs/images/p6-share-public.png) |

| 监控看板（Grafana） | 组织要求启用双因素 |
|---|---|
| ![监控](docs/images/p6-grafana.png) | ![强制双因素](docs/images/p6-mfa-required.png) |

## 架构

```
浏览器 ──HTTP/WebSocket──▶ web（Nginx：静态页面 + 反向代理）
                              ├── /api/*     ──▶ api（FastAPI，4 个进程）──┐
                              └── /collab/*  ──▶ collab（协同服务，单进程）─┤
                                                                         ▼
                                                     postgres（业务数据 + 文档内容 + 任务队列 + pgvector 向量索引）
                                                     files 数据卷 / S3（上传的文件）
                                                                         ▲
                     worker（后台任务：附件解析 / OCR / 语音转写 / 向量索引 / 自动化 / Webhook）─┘
```

| 组件 | 技术 |
|---|---|
| 前端 | React 19 + TypeScript + Vite；编辑器 TipTap 3（ProseMirror）；协同 Yjs + y-websocket |
| 接口服务 | Python 3.12、FastAPI、SQLAlchemy 2（异步）、Alembic 数据库迁移、JWT 登录 |
| 协同服务 | Python 自研，与 y-websocket 协议兼容，基于 pycrdt（Yjs 的 Rust 实现 Yrs） |
| 数据库 | PostgreSQL 16 + pgvector（HNSW 向量索引） |
| 文件存储 | 本地数据卷（默认），或任意 S3 兼容对象存储 |
| 网关 | Nginx，支持 HTTPS |
| 大模型接入 | OpenAI 兼容的 `/chat/completions`（流式）与 `/embeddings`，SSE 推送到浏览器；Markdown 结果经 DOMPurify 过滤后再显示 |
| 后台任务 | 基于 PostgreSQL 的任务队列（`FOR UPDATE SKIP LOCKED`，可多副本）；Ubuntu 24.04 镜像内置 Tesseract（中英文）、ffmpeg、poppler |

协同服务的设计要点：

- 每个页面一个房间，文档常驻内存；修改每 2 秒写回数据库，最后一人离开或服务停止时也会写回。
- 每个连接有独立的发送队列。队列中连续的文档更新会合并成一条再发送，慢客户端不会拖慢整个房间；积压过多的连接会被断开，客户端会自动重连并重新同步。

## 部署

### 环境要求

- x86_64 Linux（Ubuntu、CentOS、麒麟、统信等），Docker 20.10+ 及 Compose 插件
- 建议 4 核 8 GB 内存起步（300～400 人在线、约 100 人同时编辑）

### 方式一：服务器能联网

```bash
git clone <本仓库> weimian && cd weimian
cp .env.example .env
vi .env            # 至少修改带 ★ 的三项：数据库密码、SECRET_KEY、初始管理员
docker compose up -d
```

访问 `http://<服务器 IP>`，用 `.env` 中的管理员账号登录，然后在「设置与成员」里添加同事。

### 方式二：内网服务器不能联网（离线安装）

在一台能联网、装有 Docker 的机器上打包：

```bash
WEIMIAN_VERSION=1.0.0 ./scripts/offline-pack.sh
# 生成 offline/weimian-1.0.0.tar.gz（约 580 MB，包含全部镜像；其中 worker 镜像自带 OCR 与音视频处理工具）
```

把安装包拷到内网服务器后执行：

```bash
tar xzf weimian-1.0.0.tar.gz && cd weimian-1.0.0
./scripts/offline-install.sh
```

首次安装会自动生成 `.env`，其中的数据库密码、密钥和管理员密码都是随机生成的，管理员密码会打印在屏幕上。升级时，用新版本的安装包在原目录再执行一次 `offline-install.sh` 即可，数据和 `.env` 会保留。

### 内网镜像源与企业根证书

- 构建镜像时可通过 `.env` 中的 `PIP_INDEX_URL`、`NPM_REGISTRY` 使用内网镜像源。
- 如果网络中有做 HTTPS 解密的代理或自签证书，把根证书（PEM 格式，扩展名 `.crt`）放进 `server/certs/` 和 `web/certs/`，构建时会自动信任。

### 启用 HTTPS

1. 把证书放到 `deploy/certs/server.crt`（含中间证书链）和 `deploy/certs/server.key`。
2. 在 `.env` 中设置：
   ```
   COMPOSE_FILE=docker-compose.yml:docker-compose.https.yml
   HTTPS_PORT=443
   COOKIE_SECURE=true
   ```
3. 执行 `docker compose up -d`。HTTP 请求会自动跳转到 HTTPS。

### 主要配置项（`.env`）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `HTTP_PORT` | 80 | 对外端口 |
| `POSTGRES_PASSWORD` | — | ★ 数据库密码 |
| `SECRET_KEY` | — | ★ 登录令牌签名密钥，可用 `openssl rand -hex 32` 生成 |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | — | ★ 初始管理员，仅在系统内还没有任何用户时生效 |
| `STORAGE_DRIVER` | local | `local` 表示存放在 Docker 数据卷；`s3` 表示对接 S3 兼容存储（需同时配置 `S3_*` 各项） |
| `MAX_UPLOAD_MB` | 200 | 单个文件大小上限 |
| `DEFAULT_PAGE_LEVEL` | edit | 未单独设置共享的页面对全体成员的默认权限：`view` / `comment` / `edit` / `full` |
| `API_WORKERS` | 4 | 接口服务进程数 |
| `AI_ENABLED` | false | 是否开启大模型功能 |
| `AI_BASE_URL` / `AI_MODEL` / `AI_API_KEY` | — | 大模型服务地址（OpenAI 兼容，如 `http://10.0.0.10:8000/v1`）、模型名、密钥 |
| `EMBEDDING_ENABLED` | false | 是否开启语义检索（知识问答也会用到；关闭时问答只用关键词召回） |
| `EMBEDDING_BASE_URL` / `EMBEDDING_MODEL` / `EMBEDDING_API_KEY` | — / bge-m3 / — | 向量模型服务（OpenAI 兼容 `/embeddings`，地址为空时使用 `AI_BASE_URL`） |
| `EMBEDDING_DIM` | 1024 | 向量维度，必须与模型一致；修改后执行 `app.cli reindex --reset` |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | 600 / 80 | 切块长度与重叠（字符） |
| `RAG_TOP_K` / `RAG_MAX_CONTEXT_CHARS` | 8 / 9000 | 问答召回的片段数、送入大模型的资料字数上限 |
| `PUBLIC_URL` | — | 对外访问地址，单点登录回调与 Webhook 中的页面链接会用到 |
| `WORKER_CONCURRENCY` | 2 | 每个 worker 同时处理的任务数 |
| `OCR_ENABLED` / `OCR_LANGUAGES` | true / chi_sim+eng | 图片与扫描版 PDF 的文字识别 |
| `ASR_ENABLED` / `ASR_BASE_URL` / `ASR_MODEL` | false / — / whisper-1 | 音视频转文字服务（OpenAI 兼容，`ASR_BASE_URL` 为空时使用 `AI_BASE_URL`） |
| `LDAP_ENABLED` / `LDAP_URL` / `LDAP_BIND_DN` / `LDAP_BIND_PASSWORD` / `LDAP_BASE_DN` | — | LDAP / AD 登录；`LDAP_USER_FILTER` 中的 `{login}` 替换为用户输入；`LDAP_SYNC_GROUPS=true` 按 memberOf 同步团队 |
| `OIDC_ENABLED` / `OIDC_ISSUER` / `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | — | OIDC 单点登录，回调地址为 `${PUBLIC_URL}/api/auth/oidc/callback`；`OIDC_ALLOWED_DOMAINS` 限制邮箱域名 |
| `SSO_AUTO_CREATE` | true | 外部账号首次登录时自动开通 |
| `WEBHOOK_ALLOWED_PREFIXES` | — | 只允许推送到这些地址前缀（逗号分隔） |
| `AUDIT_RETENTION_DAYS` | 365 | 审计日志保留天数 |
| `APT_MIRROR` | — | 构建 worker 镜像时使用的内网 Ubuntu 镜像源 |
| `PASSWORD_MIN_LENGTH` / `PASSWORD_MIN_CLASSES` / `PASSWORD_MAX_AGE_DAYS` | 8 / 2 / 0 | 密码最小长度、至少包含的字符类别数（小写 / 大写 / 数字 / 符号）、有效期天数（0 不限） |
| `LOGIN_MAX_FAILURES` / `LOGIN_IP_MAX_FAILURES` / `LOGIN_WINDOW_MINUTES` / `LOGIN_LOCK_MINUTES` | 5 / 30 / 15 / 15 | 登录失败锁定：同一账号、同一来源 IP 在窗口期内的失败次数上限与锁定时长 |
| `LICENSE_PUBLIC_KEY` / `LICENSE_FILE` | — | 授权验签公钥（PEM）、授权文件路径（也可在管理后台上传） |
| `LICENSE_ENFORCE` / `UNLICENSED_SEATS` | false / 10 | 是否强制座席限制；未导入授权时允许的启用账号数 |
| `LOG_FORMAT` | text | `json` 时输出结构化日志 |
| `METRICS_TOKEN` | — | 设置后 `/metrics` 需要 Bearer 令牌 |
| `WORKER_METRICS_PORT` | 9101 | 后台任务进程的指标端口（0 关闭） |
| `GRAFANA_PASSWORD` | — | 启用监控时 Grafana 的 admin 密码 |
| `PITR_DIR` / `ARCHIVE_TIMEOUT` | ./backups/pitr / 300 | 时间点恢复的归档目录、WAL 强制切换间隔（秒，即最大数据丢失窗口） |

### 日常运维

```bash
./scripts/backup.sh                     # 备份数据库与文件到 backups/<时间>/，默认保留 14 天
./scripts/restore.sh backups/<时间>     # 从备份恢复（会覆盖当前数据）
docker compose exec api python -m app.cli reset-password --email 某人@corp.local
docker compose exec api python -m app.cli create-admin --email admin@corp.local
docker compose logs -f collab           # 查看协同服务日志
docker compose exec api python -m app.cli reindex   # 重新建立全部检索索引

# 时间点恢复（需在 COMPOSE_FILE 中加入 docker-compose.pitr.yml）
./scripts/pitr-basebackup.sh                         # 基础备份，建议每天一次，保留 7 份
./scripts/pitr-restore.sh "2026-12-20 10:30:00"     # 恢复到指定时刻（当前数据先打包留存）
```

**监控**：在 `.env` 设置 `GRAFANA_PASSWORD`，并在 `COMPOSE_FILE` 末尾加上 `:docker-compose.monitoring.yml`，执行 `docker compose up -d`，打开 `http://服务器:3000` 查看「位面 · 运行概况」。Prometheus 只监听本机 `127.0.0.1:9090`；需要邮件 / 企业微信告警时在 `deploy/monitoring/prometheus.yml` 中接入 Alertmanager。

### 升级到第六阶段

常规升级即可（`api` 启动时自动执行迁移 0006：新增安全字段、组织设置、分享链接三张表，并启用 `pg_trgm` 建立搜索索引；数据量大时建索引需要几分钟）。默认行为与之前兼容：密码策略为 8 位且至少两类字符（只对新设置的密码生效）、不强制双因素、不强制座席、对外分享开启。第六阶段起修改密码会让其他设备上的登录失效。

### 从第三阶段升级到第四阶段

第四阶段的数据库镜像换成了带 pgvector 扩展的 `pgvector/pgvector:pg16`。旧镜像 `postgres:16-alpine` 与新镜像的系统 C 库不同，中文排序规则不兼容，不能直接沿用原数据目录，需要做一次「导出 → 新镜像建库 → 导入」：

```bash
git pull                              # 或解压新的离线安装包到原目录
docker compose build                  # 离线安装包可跳过
./scripts/upgrade-pgvector.sh         # 自动备份、迁移并启动；原数据卷会完整复制一份保留
```

离线安装包的 `offline-install.sh` 检测到旧数据库镜像时会自动执行这一步。迁移会停机几分钟（视数据量而定），升级后后台会自动为已有内容建立索引。

建议用 cron 每天备份一次：`0 2 * * * cd /opt/weimian && ./scripts/backup.sh >> backups/backup.log 2>&1`

接口文档：部署后访问 `/api/docs`。

## 测试与验证结果

以下结果都是在一台 4 核虚拟机上，对 Docker Compose 部署的完整系统实测得到的。

| 测试 | 结果 |
|---|---|
| 第六阶段后端测试（20 项）：账号锁定与管理员解锁、成功登录清零计数、IP 锁定不能被伪造 `X-Forwarded-For` 绕过、密码策略（长度 / 字符类别 / 账号名 / 与原密码相同）、修改密码使其他设备下线、密码过期标记、强制下线与退出所有设备（含协同鉴权与已打开的协同连接）、TOTP（RFC 6238 测试向量）、两步登录与一次性恢复码、错误验证码计入锁定、组织强制双因素与管理员重置、组织设置与水印、授权上传（伪造签名 / 过期 / 座席上限 / 停用后释放座席）、未授权强制座席、授权签发命令行、对外分享（范围内外链接改写、子页面、附件范围、计数、撤销）、分享密码 / 过期 / 组织策略、管理概览、监控指标与安全响应头 | 全部通过（后端合计 111 项） |
| 第六阶段浏览器端到端测试（`e2e/phase6.mjs`）：首页 CSP 响应头、扫码启用双因素并保存恢复码、两步登录（错误验证码提示）、恢复码登录、退出所有设备后其他会话失效、管理后台概览与授权、开启水印与强制双因素、新成员首次登录被要求启用双因素、管理员强制下线成员、创建带密码的对外分享、外部访问者输密码查看（公式渲染、只读、水印）、撤销后失效、审计日志包含全部安全事件 | 全部通过（HTTPS），第一至第五阶段端到端测试回归通过 |
| 监控（`docker-compose.monitoring.yml`） | Prometheus 5 个采集目标全部在线，9 条告警规则加载正常，Grafana 看板自动导入 |
| 时间点恢复演练（`pitr-basebackup.sh` / `pitr-restore.sh`） | 基础备份后新建页面 A，记录时刻 T，再新建页面 B；恢复到 T 后 A 保留、B 不存在，数据库切换到新时间线，全部服务恢复正常 |
| 后端自动化测试（79 项：账号、页面树、回收站、搜索、文件、AI 接口、协同协议；权限与团队、数据库字段/记录/视图、评论通知、历史版本、模板、导入导出、只读协同连接；附件解析（文本/GB18030、Word、PPT、PDF、图片 OCR、音频转写）、失败重试、自动化（条件、通知、防循环）、API 令牌、正文接口、Webhook 签名/重试/范围/地址白名单、LDAP（含过滤器注入）、OIDC（PKCE、state、域名限制）、审计日志、过期清理；切块、向量索引的增量更新与清理、混合检索排序、权限过滤、问答引用与流式输出、无资料不调用模型、追问、写作助手各项操作、向量维度校验与服务故障降级） | 全部通过 |
| 第五阶段后端测试（12 项）：`[[标题]]` 解析与反向链接、未链接提及、权限过滤（反向链接 / 图谱 / 链接解析）、层级标签与 `#` 搜索、全局与局部图谱及标签节点、链接候选、每日笔记幂等与私有、公式 / 标签 Markdown 往返、粘贴转换、Obsidian 风格 zip 导入（frontmatter 标签、别名链接、`![[图片]]`、相对路径、文件夹笔记、隐藏目录与越界路径）、Markdown 库导出与再导入、数据库导出 | 全部通过（后端合计 91 项） |
| 第五阶段浏览器端到端测试（`e2e/phase5.mjs`）：`[[` 选择页面插入链接、`#` 层级标签、行内公式与公式块、Mermaid 实时预览、悬停预览、大纲与字数、智能粘贴 Markdown、源码模式修改、点击链接跳转并查看反向链接、点击未创建链接新建页面、标签页、全局与局部图谱、命令面板打开今日笔记、专注模式、深色主题、导出 Markdown 库并经导入对话框再导入 | 全部通过（HTTPS），第一至第四阶段端到端测试回归通过 |
| 第四阶段浏览器端到端测试（`e2e/phase4.mjs`，使用 `e2e/mock-llm.compose.yml` 模拟模型服务）：语义检索命中不含搜索词的文档、知识问答流式回答与引用跳转、多轮追问、选中文字润色替换、「/AI」续写插入、新内容自动入索引 | 全部通过（HTTPS） |
| 从第三阶段升级（`upgrade-pgvector.sh`，postgres:16-alpine → pgvector） | 71 个页面、9 个账号全部保留，迁移后自动建立索引，各阶段端到端测试均通过 |
| 第三阶段浏览器端到端测试（`e2e/phase3.mjs`）：上传 PDF 与图片后自动解析、OCR 文字插入页面、搜索命中附件文字、界面配置自动化并自动填写日期与通知、创建 API 令牌读写正文、Webhook 测试推送与失败记录、审计日志 | 全部通过（HTTPS） |
| 第二阶段浏览器端到端测试（`e2e/phase2.mjs`）：模板建库、看板拖动、表格编辑与新建选项、公式、筛选、日历、记录页面、私人页面隔离、共享与通知、只读、@提及评论、版本恢复实时同步、导出导入 Word、导入 CSV、他人修改自动刷新 | 全部通过（HTTPS） |
| 浏览器端到端测试：两人同时编辑、光标与头像、同时输入不丢字、粘贴图片、重新打开后内容仍在、搜索、回收站 | 全部通过（HTTP 与 HTTPS 下均通过） |
| 编辑中重启协同服务 | 内容不丢失，浏览器自动重连后可继续编辑 |
| 备份 → 模拟误删 → 恢复 | 数据与文件完整恢复 |
| 离线安装包在清空所有镜像后全新安装 | 安装成功，端到端测试通过 |
| 压测：100 人同时编辑同一页面（每人 10 次）+ 300 人同时浏览 | 100 个客户端最终内容完全一致，且全部写入数据库；浏览请求 p50 18 ms、p95 168 ms，无失败；协同服务约占 0.5 个 CPU 核 |

关于压测中的协同延迟：压测时 100 个模拟客户端和被测服务运行在同一台 4 核机器上，模拟客户端自身占用了约 2.5 个核，因此测得的同步延迟（p50 0.2～2.6 秒）主要受压测机 CPU 不足影响。压测期间服务端发送队列始终为 0，说明服务端能及时转发所有更新。正式上线前，建议在目标服务器上、从另外的机器发起压测复核一次，方法见下文。

## 开发

```bash
# 后端（需要一个 PostgreSQL，可以用 docker run -d -p 5432:5432 -e POSTGRES_USER=weimian -e POSTGRES_PASSWORD=weimian pgvector/pgvector:pg16）
cd server
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000     # 接口服务
uvicorn app.collab:app --port 8001            # 协同服务

# 后端测试（使用独立的 weimian_test 数据库，需先创建）
pytest

# 前端（开发服务器把 /api 和 /collab 代理到本机 8000/8001 端口）
cd web && npm install && npm run dev

# 端到端测试与压测（针对已部署的系统）
cd e2e && npm install && npx playwright install chromium
BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... npm run smoke
BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase2.mjs
BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase3.mjs
# 第四阶段需要模型服务；没有时可用模拟服务：
# COMPOSE_FILE=docker-compose.yml:e2e/mock-llm.compose.yml docker compose up -d
BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase4.mjs
BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase5.mjs
BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... node phase6.mjs   # 结束时自动恢复组织设置并关闭管理员双因素
BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... EDITORS=100 READERS=300 npm run load
```

### 目录结构

```
server/            Python 后端
  app/main.py      接口服务入口
  app/collab.py    实时协同服务
  app/worker.py    后台任务进程（任务队列、重试、定期清理）
  app/fileproc.py  附件解析：文字提取 / OCR / 语音转写 / 缩略图
  app/automations.py  数据库自动化
  app/events.py    业务事件与 Webhook
  app/sso.py       LDAP 与 OIDC 单点登录
  app/audit.py     审计日志
  app/routers/     接口：auth、users、groups、pages、databases、rules、comments、versions、transfer、files、integrations、ai
  app/ai.py        大模型接入层（OpenAI 兼容）
  app/storage.py   文件存储（本地 / S3）
  alembic/         数据库迁移
  tests/           后端测试
web/               React 前端
  src/editor/      协同编辑器、「/」命令菜单
  src/components/  侧边栏、页面、搜索、回收站、设置
e2e/               浏览器端到端测试与压测脚本
scripts/           离线打包 / 安装、备份 / 恢复
deploy/            HTTPS 配置模板与证书目录
```
