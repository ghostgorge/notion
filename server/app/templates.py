"""内置模板。文档模板用 Markdown 书写，数据库模板定义字段、视图和示例记录。"""

from .dbschema import new_id, option

DOC_TEMPLATES = {
    "meeting": {
        "name": "会议纪要",
        "icon": "📝",
        "description": "议题、讨论要点、决议与待办",
        "markdown": """**时间：**
**地点：**
**参会人：**
**记录人：**

## 议题

1.

## 讨论要点

-

## 决议

-

## 待办事项

- [ ] 事项 / 负责人 / 截止日期
""",
    },
    "weekly": {
        "name": "周报",
        "icon": "📅",
        "description": "本周完成、下周计划、风险与求助",
        "markdown": """## 本周完成

-

## 进行中

| 事项 | 进度 | 预计完成 |
|---|---|---|
|  |  |  |

## 下周计划

- [ ]

## 风险与需要的支持

> 没有可写「无」
""",
    },
    "project": {
        "name": "项目计划",
        "icon": "🎯",
        "description": "背景目标、范围、里程碑与分工",
        "markdown": """## 背景与目标

## 范围

**包含：**

-

**不包含：**

-

## 里程碑

| 里程碑 | 时间 | 交付物 | 负责人 |
|---|---|---|---|
| 立项 |  |  |  |
| 上线 |  |  |  |

## 分工

-

## 风险

| 风险 | 影响 | 应对措施 |
|---|---|---|
|  |  |  |
""",
    },
    "prd": {
        "name": "需求文档",
        "icon": "📌",
        "description": "用户场景、功能需求、验收标准",
        "markdown": """## 背景

## 目标用户与场景

## 功能需求

### 需求一

**描述：**

**验收标准：**

- [ ]

## 非功能需求

- 性能：
- 安全：

## 待确认问题

-
""",
    },
    "onboarding": {
        "name": "新员工入职指南",
        "icon": "📚",
        "description": "第一周安排、常用系统与联系人",
        "markdown": """欢迎加入！这份指南帮助你快速熟悉团队。

## 第一周安排

- [ ] 领取电脑与工牌
- [ ] 开通邮箱、位面等账号
- [ ] 与导师见面
- [ ] 阅读团队规范

## 常用系统

| 系统 | 用途 | 地址 |
|---|---|---|
| 位面 | 文档与知识库 |  |

## 联系人

- 导师：
- 行政：
- IT 支持：
""",
    },
}


def _task_board() -> dict:
    status = [option("待处理", "gray"), option("进行中", "blue"), option("已完成", "green")]
    priority = [option("高", "red"), option("中", "orange"), option("低", "gray")]
    p_status, p_owner, p_due, p_pri = new_id(), new_id(), new_id(), new_id()
    schema = {
        "properties": [
            {"id": "title", "name": "任务", "type": "title"},
            {"id": p_status, "name": "状态", "type": "select", "options": status},
            {"id": p_pri, "name": "优先级", "type": "select", "options": priority},
            {"id": p_owner, "name": "负责人", "type": "person"},
            {"id": p_due, "name": "截止日期", "type": "date"},
        ]
    }
    views = [
        {"name": "看板", "type": "board", "config": {"group_by": p_status}},
        {"name": "全部任务", "type": "table", "config": {"sorts": [{"property": p_due, "direction": "asc"}]}},
        {"name": "日历", "type": "calendar", "config": {"date_property": p_due}},
    ]
    rows = [
        {"title": "梳理需求", "properties": {p_status: status[2]["id"], p_pri: priority[0]["id"]}},
        {"title": "完成设计稿", "properties": {p_status: status[1]["id"], p_pri: priority[1]["id"]}},
        {"title": "联调测试", "properties": {p_status: status[0]["id"], p_pri: priority[1]["id"]}},
    ]
    return {"schema": schema, "views": views, "rows": rows}


def _project_tracker() -> dict:
    stage = [option("规划中", "gray"), option("开发中", "blue"), option("测试中", "orange"), option("已上线", "green")]
    p_stage, p_owner, p_start, p_end, p_progress = new_id(), new_id(), new_id(), new_id(), new_id()
    schema = {
        "properties": [
            {"id": "title", "name": "项目", "type": "title"},
            {"id": p_stage, "name": "阶段", "type": "select", "options": stage},
            {"id": p_owner, "name": "负责人", "type": "person"},
            {"id": p_start, "name": "开始日期", "type": "date"},
            {"id": p_end, "name": "计划上线", "type": "date"},
            {"id": p_progress, "name": "进度（%）", "type": "number"},
            {"id": new_id(), "name": "进度条", "type": "formula", "expression": f'prop("进度（%）") + "%"'},
        ]
    }
    views = [
        {"name": "项目列表", "type": "table", "config": {}},
        {"name": "按阶段", "type": "board", "config": {"group_by": p_stage}},
    ]
    return {"schema": schema, "views": views, "rows": []}


DATABASE_TEMPLATES = {
    "tasks": {"name": "任务看板", "icon": "✅", "description": "按状态拖动任务卡片，含表格与日历视图", "build": _task_board},
    "projects": {"name": "项目进度表", "icon": "📊", "description": "跟踪各项目的阶段、负责人和上线时间", "build": _project_tracker},
}


def builtin_list() -> list[dict]:
    out = [{"key": k, "name": v["name"], "icon": v["icon"], "description": v["description"], "kind": "doc"} for k, v in DOC_TEMPLATES.items()]
    out += [{"key": k, "name": v["name"], "icon": v["icon"], "description": v["description"], "kind": "database"} for k, v in DATABASE_TEMPLATES.items()]
    return out
