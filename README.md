# 位面

面向企业内网的知识协作平台：块编辑器 + 多人实时协同 + 页面树，可在不联网的 Linux 服务器上用 Docker 一键部署。

![编辑器](docs/images/editor.png)

| 「/」命令插入块 | 全文搜索（Ctrl + K） |
|---|---|
| ![命令菜单](docs/images/slash-menu.png) | ![搜索](docs/images/search.png) |

## 当前进度

第一、二阶段已完成。

| 阶段 | 内容 | 状态 |
|---|---|---|
| 第一阶段 | 账号登录、页面树、块编辑器、实时协同、文件上传、全文搜索、Docker 部署、大模型接口预留 | ✅ 已完成 |
| 第二阶段 | 数据库与多视图（表格/看板/日历/画廊/列表）、页面级权限与团队、评论与通知、历史版本、模板、导入导出 | ✅ 已完成 |
| 第三阶段 | 多模态解析（OCR / 语音转文字）、自动化规则、API / Webhook、LDAP / SSO、审计日志 | 未开始 |
| 第四阶段 | 内网大模型应用（问答、写作）、语义检索 | 未开始（接口已预留） |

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

## 架构

```
浏览器 ──HTTP/WebSocket──▶ web（Nginx：静态页面 + 反向代理）
                              ├── /api/*     ──▶ api（FastAPI，4 个进程）──┐
                              └── /collab/*  ──▶ collab（协同服务，单进程）─┤
                                                                         ▼
                                                     postgres（业务数据 + 文档内容）
                                                     files 数据卷 / S3（上传的文件）
```

| 组件 | 技术 |
|---|---|
| 前端 | React 19 + TypeScript + Vite；编辑器 TipTap 3（ProseMirror）；协同 Yjs + y-websocket |
| 接口服务 | Python 3.12、FastAPI、SQLAlchemy 2（异步）、Alembic 数据库迁移、JWT 登录 |
| 协同服务 | Python 自研，与 y-websocket 协议兼容，基于 pycrdt（Yjs 的 Rust 实现 Yrs） |
| 数据库 | PostgreSQL 16 |
| 文件存储 | 本地数据卷（默认），或任意 S3 兼容对象存储 |
| 网关 | Nginx，支持 HTTPS |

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
# 生成 offline/weimian-1.0.0.tar.gz（约 210 MB，包含全部镜像）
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

### 日常运维

```bash
./scripts/backup.sh                     # 备份数据库与文件到 backups/<时间>/，默认保留 14 天
./scripts/restore.sh backups/<时间>     # 从备份恢复（会覆盖当前数据）
docker compose exec api python -m app.cli reset-password --email 某人@corp.local
docker compose exec api python -m app.cli create-admin --email admin@corp.local
docker compose logs -f collab           # 查看协同服务日志
```

建议用 cron 每天备份一次：`0 2 * * * cd /opt/weimian && ./scripts/backup.sh >> backups/backup.log 2>&1`

接口文档：部署后访问 `/api/docs`。

## 测试与验证结果

以下结果都是在一台 4 核虚拟机上，对 Docker Compose 部署的完整系统实测得到的。

| 测试 | 结果 |
|---|---|
| 后端自动化测试（51 项：账号、页面树、回收站、搜索、文件、AI 接口、协同协议；权限与团队、数据库字段/记录/视图、评论通知、历史版本、模板、导入导出、只读协同连接） | 全部通过 |
| 第二阶段浏览器端到端测试（`e2e/phase2.mjs`）：模板建库、看板拖动、表格编辑与新建选项、公式、筛选、日历、记录页面、私人页面隔离、共享与通知、只读、@提及评论、版本恢复实时同步、导出导入 Word、导入 CSV、他人修改自动刷新 | 全部通过（HTTPS） |
| 浏览器端到端测试：两人同时编辑、光标与头像、同时输入不丢字、粘贴图片、重新打开后内容仍在、搜索、回收站 | 全部通过（HTTP 与 HTTPS 下均通过） |
| 编辑中重启协同服务 | 内容不丢失，浏览器自动重连后可继续编辑 |
| 备份 → 模拟误删 → 恢复 | 数据与文件完整恢复 |
| 离线安装包在清空所有镜像后全新安装 | 安装成功，端到端测试通过 |
| 压测：100 人同时编辑同一页面（每人 10 次）+ 300 人同时浏览 | 100 个客户端最终内容完全一致，且全部写入数据库；浏览请求 p50 18 ms、p95 168 ms，无失败；协同服务约占 0.5 个 CPU 核 |

关于压测中的协同延迟：压测时 100 个模拟客户端和被测服务运行在同一台 4 核机器上，模拟客户端自身占用了约 2.5 个核，因此测得的同步延迟（p50 0.2～2.6 秒）主要受压测机 CPU 不足影响。压测期间服务端发送队列始终为 0，说明服务端能及时转发所有更新。正式上线前，建议在目标服务器上、从另外的机器发起压测复核一次，方法见下文。

## 开发

```bash
# 后端（需要一个 PostgreSQL，可以用 docker run -d -p 5432:5432 -e POSTGRES_USER=weimian -e POSTGRES_PASSWORD=weimian postgres:16-alpine）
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
BASE_URL=http://localhost ADMIN_EMAIL=... ADMIN_PASSWORD=... EDITORS=100 READERS=300 npm run load
```

### 目录结构

```
server/            Python 后端
  app/main.py      接口服务入口
  app/collab.py    实时协同服务
  app/routers/     接口：auth、users、pages、files、ai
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
