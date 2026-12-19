"""团队（成员分组）：管理员维护，所有成员可查看（共享页面时选择）。"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db import get_session
from ..models import Group, GroupMember, PagePermission, User
from ..schemas import GroupIn, GroupOut
from ..security import admin_user, current_user

router = APIRouter(prefix="/api/groups", tags=["groups"])


async def _out(session: AsyncSession, group: Group) -> GroupOut:
    out = GroupOut.model_validate(group)
    out.member_ids = list((await session.execute(select(GroupMember.user_id).where(GroupMember.group_id == group.id))).scalars())
    return out


@router.get("", response_model=list[GroupOut])
async def list_groups(_: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    groups = (await session.execute(select(Group).order_by(Group.name))).scalars().all()
    members = (await session.execute(select(GroupMember))).scalars().all()
    by_group: dict[uuid.UUID, list[uuid.UUID]] = {}
    for m in members:
        by_group.setdefault(m.group_id, []).append(m.user_id)
    out = []
    for g in groups:
        item = GroupOut.model_validate(g)
        item.member_ids = by_group.get(g.id, [])
        out.append(item)
    return out


async def _set_members(session: AsyncSession, group_id: uuid.UUID, member_ids: list[uuid.UUID]) -> None:
    ids = set(member_ids)
    if ids:
        found = set((await session.execute(select(User.id).where(User.id.in_(ids)))).scalars())
        if found != ids:
            raise HTTPException(400, "部分成员不存在")
    await session.execute(delete(GroupMember).where(GroupMember.group_id == group_id))
    for uid in ids:
        session.add(GroupMember(group_id=group_id, user_id=uid))


async def _check_name(session: AsyncSession, name: str, exclude: uuid.UUID | None = None) -> None:
    cond = [func.lower(Group.name) == name.lower()]
    if exclude:
        cond.append(Group.id != exclude)
    if await session.scalar(select(func.count()).select_from(Group).where(*cond)):
        raise HTTPException(409, "团队名称已存在")


@router.post("", response_model=GroupOut, status_code=201)
async def create_group(body: GroupIn, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    name = body.name.strip()
    await _check_name(session, name)
    group = Group(name=name, description=body.description)
    session.add(group)
    await session.flush()
    await _set_members(session, group.id, body.member_ids)
    audit.record(session, "group.create", user=admin, request=request, target_type="group", target_id=group.id, target_title=name,
                 detail={"members": len(body.member_ids)})
    await session.commit()
    return await _out(session, group)


@router.put("/{group_id}", response_model=GroupOut)
async def update_group(
    group_id: uuid.UUID, body: GroupIn, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)
):
    group = await session.get(Group, group_id)
    if group is None:
        raise HTTPException(404, "团队不存在")
    name = body.name.strip()
    await _check_name(session, name, group_id)
    group.name = name
    group.description = body.description
    await _set_members(session, group_id, body.member_ids)
    audit.record(session, "group.update", user=admin, request=request, target_type="group", target_id=group_id, target_title=name,
                 detail={"members": len(body.member_ids)})
    await session.commit()
    return await _out(session, group)


@router.delete("/{group_id}", status_code=204)
async def delete_group(group_id: uuid.UUID, request: Request, admin: User = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    group = await session.get(Group, group_id)
    if group is None:
        raise HTTPException(404, "团队不存在")
    await session.execute(delete(PagePermission).where(PagePermission.subject_type == "group", PagePermission.subject_id == group_id))
    audit.record(session, "group.delete", user=admin, request=request, target_type="group", target_id=group_id, target_title=group.name)
    await session.delete(group)
    await session.commit()
