"""数据库字段定义与字段值校验。

字段（property）结构：{"id": "p_xxx", "name": "状态", "type": "select", ...}
  title          标题（每个数据库有且仅有一个，id 固定为 "title"，值存放在记录页面的 title 中）
  text / number / url / checkbox
  select         单选，options: [{"id", "name", "color"}]，值为选项 id
  multi_select   多选，值为选项 id 列表
  date           日期，值为 "YYYY-MM-DD" 或 "YYYY-MM-DDTHH:MM"
  person         成员，值为用户 id 列表
  relation       关联，database_id: 目标数据库，值为目标记录 id 列表
  rollup         汇总（只读）：relation: 关联字段 id，target: 目标字段 id，fn: count|sum|avg|min|max|show
  formula        公式（只读）：expression，在前端计算
  created_time / updated_time / created_by   系统字段（只读）
"""

import re
import secrets

from fastapi import HTTPException

TYPES = {
    "title", "text", "number", "url", "checkbox", "select", "multi_select", "date", "person",
    "relation", "rollup", "formula", "created_time", "updated_time", "created_by",
}
COMPUTED = {"rollup", "formula", "created_time", "updated_time", "created_by", "title"}
COLORS = ["gray", "brown", "orange", "yellow", "green", "blue", "purple", "pink", "red"]
VIEW_TYPES = {"table", "board", "calendar", "gallery", "list"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$")


def new_id(prefix: str = "p") -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


def option(name: str, color: str | None = None, index: int = 0) -> dict:
    return {"id": new_id("o"), "name": name, "color": color or COLORS[index % len(COLORS)]}


def default_schema() -> dict:
    return {
        "properties": [
            {"id": "title", "name": "名称", "type": "title"},
            {"id": new_id(), "name": "状态", "type": "select", "options": [option("待处理", "gray"), option("进行中", "blue"), option("已完成", "green")]},
            {"id": new_id(), "name": "负责人", "type": "person"},
            {"id": new_id(), "name": "日期", "type": "date"},
        ]
    }


def validate_schema(schema: dict) -> dict:
    props = schema.get("properties")
    if not isinstance(props, list) or not props:
        raise HTTPException(400, "字段列表不能为空")
    seen, out = set(), []
    for p in props:
        if not isinstance(p, dict) or p.get("type") not in TYPES:
            raise HTTPException(400, f"不支持的字段类型：{p.get('type') if isinstance(p, dict) else p}")
        pid = str(p.get("id") or new_id())
        if pid in seen:
            raise HTTPException(400, f"字段 id 重复：{pid}")
        seen.add(pid)
        name = str(p.get("name") or "").strip()[:100] or "未命名字段"
        clean = {**p, "id": pid, "name": name}
        if p["type"] in ("select", "multi_select"):
            opts = []
            for i, o in enumerate(p.get("options") or []):
                opts.append({"id": str(o.get("id") or new_id("o")), "name": str(o.get("name") or "")[:100], "color": o.get("color") if o.get("color") in COLORS else COLORS[i % len(COLORS)]})
            clean["options"] = opts
        out.append(clean)
    titles = [p for p in out if p["type"] == "title"]
    if len(titles) != 1 or titles[0]["id"] != "title":
        raise HTTPException(400, "数据库必须有且仅有一个标题字段（id 为 title）")
    return {**schema, "properties": out}


def _prop_map(schema: dict) -> dict[str, dict]:
    return {p["id"]: p for p in (schema or {}).get("properties", [])}


def clean_values(schema: dict, values: dict, users: set | None = None) -> dict:
    """按字段类型校验并规范化记录的字段值；未知字段与只读字段会被忽略。"""
    props = _prop_map(schema)
    out = {}
    for key, value in (values or {}).items():
        prop = props.get(key)
        if prop is None or prop["type"] in COMPUTED:
            continue
        t = prop["type"]
        if value is None or value == "" or value == []:
            out[key] = None
            continue
        try:
            if t in ("text", "url"):
                v = str(value)[:10000]
            elif t == "number":
                v = float(value)
                if v.is_integer():
                    v = int(v)
            elif t == "checkbox":
                v = bool(value)
            elif t == "select":
                ids = {o["id"] for o in prop.get("options", [])}
                v = str(value)
                if v not in ids:
                    raise ValueError
            elif t == "multi_select":
                ids = {o["id"] for o in prop.get("options", [])}
                v = [str(x) for x in value if str(x) in ids]
            elif t == "date":
                v = str(value)
                if not _DATE.match(v):
                    raise ValueError
            elif t in ("person", "relation"):
                v = [str(x) for x in value]
            else:
                continue
        except (TypeError, ValueError):
            raise HTTPException(400, f"字段「{prop['name']}」的值不正确") from None
        out[key] = v
    return out


def text_value(schema: dict, prop_id: str, value, users: dict | None = None) -> str:
    """把字段值转成文字（用于导出 CSV、搜索）。"""
    prop = _prop_map(schema).get(prop_id)
    if prop is None or value is None:
        return ""
    t = prop["type"]
    if t in ("select", "multi_select"):
        names = {o["id"]: o["name"] for o in prop.get("options", [])}
        ids = value if isinstance(value, list) else [value]
        return ", ".join(names.get(i, "") for i in ids if i in names)
    if t == "checkbox":
        return "是" if value else "否"
    if t == "person":
        return ", ".join((users or {}).get(u, u) for u in value)
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)
