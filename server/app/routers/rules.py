"""数据库自动化规则的增删改查。需要数据库的编辑权限。"""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import automations, pagesvc
from ..db import get_session
from ..models import Automation, User
from ..permissions import require
from ..security import current_user

router = APIRouter(prefix="/api", tags=["automations"])
MAX_RULES = 50


class AutomationIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    enabled: bool = True
    trigger: dict
    conditions: list[dict] = Field(default_factory=list, max_length=20)
    actions: list[dict] = Field(min_length=1, max_length=10)


class AutomationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    database_id: uuid.UUID
    name: str
    enabled: bool
    trigger: dict
    conditions: list
    actions: list
    run_count: int
    last_run_at: datetime | None
    last_error: str | None
    created_at: datetime


async def _db(session: AsyncSession, user: User, db_id: uuid.UUID):
    db = await pagesvc.live_page(session, db_id)
    if db.kind != "database":
        raise HTTPException(404, "数据库不存在")
    return db


@router.get("/databases/{db_id}/automations", response_model=list[AutomationOut])
async def list_rules(db_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await _db(session, user, db_id)
    await require(session, user, db_id, "edit")
    rows = await session.execute(select(Automation).where(Automation.database_id == db_id).order_by(Automation.created_at))
    return rows.scalars().all()


@router.post("/databases/{db_id}/automations", response_model=AutomationOut, status_code=201)
async def create_rule(db_id: uuid.UUID, body: AutomationIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    db = await _db(session, user, db_id)
    await require(session, user, db_id, "edit")
    count = len((await session.execute(select(Automation.id).where(Automation.database_id == db_id))).all())
    if count >= MAX_RULES:
        raise HTTPException(400, f"每个数据库最多 {MAX_RULES} 条自动化")
    trigger, conditions, actions = automations.validate(db.db_schema, body.trigger, body.conditions, body.actions)
    rule = Automation(database_id=db_id, name=body.name.strip(), enabled=body.enabled, trigger=trigger,
                      conditions=conditions, actions=actions, created_by=user.id, run_count=0)
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return rule


async def _rule(session: AsyncSession, user: User, rule_id: uuid.UUID) -> tuple[Automation, object]:
    rule = await session.get(Automation, rule_id)
    if rule is None:
        raise HTTPException(404, "自动化不存在")
    db = await _db(session, user, rule.database_id)
    await require(session, user, db.id, "edit")
    return rule, db


@router.put("/automations/{rule_id}", response_model=AutomationOut)
async def update_rule(rule_id: uuid.UUID, body: AutomationIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rule, db = await _rule(session, user, rule_id)
    rule.trigger, rule.conditions, rule.actions = automations.validate(db.db_schema, body.trigger, body.conditions, body.actions)
    rule.name = body.name.strip()
    rule.enabled = body.enabled
    await session.commit()
    await session.refresh(rule)
    return rule


@router.delete("/automations/{rule_id}", status_code=204)
async def delete_rule(rule_id: uuid.UUID, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rule, _ = await _rule(session, user, rule_id)
    await session.delete(rule)
    await session.commit()
