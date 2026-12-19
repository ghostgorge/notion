"""数据库自动化：当记录被创建或字段被修改时，满足条件就执行动作。

规则结构（Automation 表）：
  trigger     {"type": "row_created"}
              {"type": "property_changed", "property": 字段 id, "to": 可选，变成的值}
  conditions  [{"property": 字段 id, "op": 运算符, "value": 值}]，全部满足才执行
              op: eq neq contains not_contains empty not_empty gt lt checked unchecked
  actions     {"type": "set_property", "property": 字段 id, "value": 值}
                  值可以是 "{{now}}"、"{{today}}"（日期字段）、"{{actor}}"（成员字段：触发人）
              {"type": "notify", "users": [用户 id], "person_property": 成员字段 id, "message": 文本}
                  message 中可以使用 {{title}}、{{actor}}、{{database}}
              {"type": "webhook", "url": 地址}   以 POST JSON 推送这条记录
"""

import json
import logging
import uuid
from datetime import UTC, datetime

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import events
from .dbschema import clean_values, text_value
from .models import Automation, Notification, Page, User

log = logging.getLogger("weimian.automations")

TRIGGERS = {"row_created", "property_changed"}
OPS = {"eq", "neq", "contains", "not_contains", "empty", "not_empty", "gt", "lt", "checked", "unchecked"}
ACTIONS = {"set_property", "notify", "webhook"}


def _props(schema: dict) -> dict[str, dict]:
    return {p["id"]: p for p in (schema or {}).get("properties", [])}


def validate(schema: dict, trigger: dict, conditions: list, actions: list) -> tuple[dict, list, list]:
    props = _props(schema)
    if trigger.get("type") not in TRIGGERS:
        raise HTTPException(400, "不支持的触发条件")
    if trigger["type"] == "property_changed" and trigger.get("property") not in props:
        raise HTTPException(400, "触发字段不存在")
    for c in conditions:
        if c.get("property") not in props or c.get("op") not in OPS:
            raise HTTPException(400, "筛选条件无效")
    if not actions:
        raise HTTPException(400, "至少需要一个动作")
    for a in actions:
        t = a.get("type")
        if t not in ACTIONS:
            raise HTTPException(400, f"不支持的动作：{t}")
        if t == "set_property":
            p = props.get(a.get("property"))
            if p is None or p["type"] in ("rollup", "formula", "created_time", "updated_time", "created_by"):
                raise HTTPException(400, "无法修改该字段")
        if t == "webhook" and not events.url_allowed(str(a.get("url") or "")):
            raise HTTPException(400, "推送地址无效或不在允许范围内")
        if t == "notify" and not a.get("users") and not a.get("person_property"):
            raise HTTPException(400, "请选择通知对象")
    return trigger, conditions, actions


def _value(row: Page, pid: str):
    if pid == "title":
        return row.title
    return (row.properties or {}).get(pid)


def _is_empty(v) -> bool:
    return v is None or v == "" or v == [] or v is False


def _match(prop: dict, v, op: str, target) -> bool:
    if op == "empty":
        return _is_empty(v)
    if op == "not_empty":
        return not _is_empty(v)
    if op == "checked":
        return v is True
    if op == "unchecked":
        return v is not True
    if op in ("gt", "lt"):
        try:
            a, b = (float(v), float(target)) if prop["type"] == "number" else (str(v or ""), str(target or ""))
        except (TypeError, ValueError):
            return False
        if v is None or v == "":
            return False
        return a > b if op == "gt" else a < b
    if isinstance(v, list):
        hit = target in v
        return hit if op in ("eq", "contains") else not hit
    if op in ("contains", "not_contains"):
        hit = str(target or "").lower() in str(v or "").lower()
        return hit if op == "contains" else not hit
    same = (v if v is not None else "") == (target if target is not None else "")
    if prop["type"] == "number" and v is not None and target not in (None, ""):
        try:
            same = float(v) == float(target)
        except (TypeError, ValueError):
            same = False
    return same if op == "eq" else not same


def matches(rule: Automation, schema: dict, row: Page, event: str, changed: list[str], before: dict) -> bool:
    props = _props(schema)
    trig = rule.trigger or {}
    if trig.get("type") == "row_created":
        if event != "created":
            return False
    elif trig.get("type") == "property_changed":
        pid = trig.get("property")
        if event != "updated" or pid not in changed:
            return False
        if "to" in trig and trig["to"] not in (None, ""):
            prop = props.get(pid)
            if prop is None or not _match(prop, _value(row, pid), "eq", trig["to"]):
                return False
            # 值本来就是目标值时不重复触发
            if pid in before and before.get(pid) == _value(row, pid):
                return False
    else:
        return False
    for c in rule.conditions or []:
        prop = props.get(c.get("property"))
        if prop is None or not _match(prop, _value(row, prop["id"]), c.get("op"), c.get("value")):
            return False
    return True


def _render(template: str, row: Page, db: Page, actor: User | None) -> str:
    return (
        template.replace("{{title}}", row.title or "未命名")
        .replace("{{database}}", db.title or "未命名数据库")
        .replace("{{actor}}", actor.name if actor else "自动化")
    )


async def run_rule(session: AsyncSession, rule: Automation, db: Page, row: Page, actor: User | None) -> list[str]:
    """执行规则的全部动作，返回被修改的字段 id。"""
    props = _props(db.db_schema)
    changed: list[str] = []
    for a in rule.actions or []:
        t = a.get("type")
        if t == "set_property":
            pid = a["property"]
            value = a.get("value")
            now = datetime.now()
            if value == "{{now}}":
                value = now.strftime("%Y-%m-%dT%H:%M")
            elif value == "{{today}}":
                value = now.strftime("%Y-%m-%d")
            elif value == "{{actor}}":
                value = [str(actor.id)] if actor else []
            if pid == "title":
                row.title = str(value or "")[:500]
            else:
                cleaned = clean_values(db.db_schema, {pid: value})
                row.properties = {**(row.properties or {}), **cleaned}
            changed.append(pid)
        elif t == "notify":
            targets = {str(u) for u in a.get("users") or []}
            pp = a.get("person_property")
            if pp and props.get(pp, {}).get("type") == "person":
                targets |= {str(u) for u in (row.properties or {}).get(pp) or []}
            message = _render(str(a.get("message") or "「{{title}}」触发了自动化"), row, db, actor)
            for uid in targets:
                try:
                    user_id = uuid.UUID(uid)
                except ValueError:
                    continue
                if await session.get(User, user_id) is None:
                    continue
                session.add(Notification(user_id=user_id, type="automation", page_id=row.id,
                                         actor_id=actor.id if actor else None, body=f"{rule.name}：{message}"[:2000]))
        elif t == "webhook":
            url = str(a.get("url") or "")
            if not events.url_allowed(url):
                raise RuntimeError("推送地址不在允许范围内")
            values = {p["name"]: text_value(db.db_schema, pid, _value(row, pid)) for pid, p in props.items()
                      if p["type"] not in ("rollup", "formula")}
            payload = {"automation": rule.name, "database": {"id": str(db.id), "title": db.title},
                       "row": {**events.page_payload(row), "values": values}}
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(url, content=json.dumps(payload, ensure_ascii=False).encode(),
                                         headers={"Content-Type": "application/json", "User-Agent": "weimian-automation"})
                resp.raise_for_status()
    if changed:
        row.updated_at = datetime.now(UTC)
        db.updated_at = datetime.now(UTC)
    return changed


async def handle(session: AsyncSession, payload: dict) -> None:
    """worker 任务 automation.run。"""
    row = await session.get(Page, uuid.UUID(payload["row_id"]))
    if row is None or row.deleted_at is not None or row.parent_id is None:
        return
    db = await session.get(Page, row.parent_id)
    if db is None or db.deleted_at is not None:
        return
    actor = await session.get(User, uuid.UUID(payload["actor_id"])) if payload.get("actor_id") else None
    rules = (await session.execute(
        select(Automation).where(Automation.database_id == db.id, Automation.enabled.is_(True)).order_by(Automation.created_at)
    )).scalars()
    all_changed: list[str] = []
    for rule in rules:
        if not matches(rule, db.db_schema, row, payload["event"], payload.get("changed") or [], payload.get("before") or {}):
            continue
        try:
            async with session.begin_nested():
                all_changed += await run_rule(session, rule, db, row, actor)
            rule.last_error = None
        except Exception as exc:  # noqa: BLE001  单条规则失败不影响其他规则
            log.warning("automation %s failed: %s", rule.id, exc)
            rule.last_error = str(exc)[:1000]
        rule.run_count = (rule.run_count or 0) + 1
        rule.last_run_at = datetime.now(UTC)
    if all_changed:
        await events.row_event(session, "updated", row, actor=None, changed=sorted(set(all_changed)), from_automation=True)
    await session.commit()
