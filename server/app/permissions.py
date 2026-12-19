"""页面权限。

规则：
  * 管理员对所有页面拥有「完全控制」。
  * 页面 share_mode=inherit 时沿用上级页面的权限；一直到顶层都没有自定义时，使用全员默认权限
    （DEFAULT_PAGE_LEVEL，默认「可编辑」）。
  * share_mode=custom 的页面只按自己的权限列表授权（全员 / 指定成员 / 团队），不在列表中的人无权访问。
    其子页面默认继承这份列表。
  * 一个人同时命中多条时取最高级别。

级别：none < view（可查看）< comment（可评论）< edit（可编辑）< full（完全控制：可管理权限、彻底删除）
"""

import uuid
from dataclasses import dataclass, field

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import GroupMember, Page, PagePermission, User

LEVELS = {"none": 0, "view": 1, "comment": 2, "edit": 3, "full": 4}
LEVEL_NAMES = {"none": "无权访问", "view": "可查看", "comment": "可评论", "edit": "可编辑", "full": "完全控制"}


def at_least(level: str, required: str) -> bool:
    return LEVELS.get(level, 0) >= LEVELS[required]


def default_level() -> str:
    level = get_settings().default_page_level
    return level if level in LEVELS else "edit"


@dataclass
class Subject:
    """一个用户在权限计算中的身份：本人 + 所在团队。"""

    user_id: uuid.UUID
    is_admin: bool
    group_ids: set[uuid.UUID] = field(default_factory=set)


async def subject_for(session: AsyncSession, user: User) -> Subject:
    groups = await session.execute(select(GroupMember.group_id).where(GroupMember.user_id == user.id))
    return Subject(user.id, user.role == "admin", set(groups.scalars()))


def level_from_entries(entries: list[PagePermission], subject: Subject) -> str:
    best = "none"
    for e in entries:
        hit = (
            e.subject_type == "everyone"
            or (e.subject_type == "user" and e.subject_id == subject.user_id)
            or (e.subject_type == "group" and e.subject_id in subject.group_ids)
        )
        if hit and LEVELS[e.level] > LEVELS[best]:
            best = e.level
    return best


class Resolver:
    """一次性加载全部页面与权限，批量计算（用于页面树、搜索等列表场景）。"""

    def __init__(self, pages: list[tuple[uuid.UUID, uuid.UUID | None, str]], entries: list[PagePermission], subject: Subject):
        self.parent = {pid: parent for pid, parent, _ in pages}
        self.mode = {pid: mode for pid, _, mode in pages}
        self.entries: dict[uuid.UUID, list[PagePermission]] = {}
        for e in entries:
            self.entries.setdefault(e.page_id, []).append(e)
        self.subject = subject
        self._cache: dict[uuid.UUID, str] = {}

    @classmethod
    async def load(cls, session: AsyncSession, subject: Subject) -> "Resolver":
        pages = (await session.execute(select(Page.id, Page.parent_id, Page.share_mode))).all()
        entries = list((await session.execute(select(PagePermission))).scalars())
        return cls([tuple(p) for p in pages], entries, subject)

    def source(self, page_id: uuid.UUID) -> uuid.UUID | None:
        """返回决定该页面权限的页面（最近的 custom 祖先，含自己）；None 表示使用全员默认。"""
        seen = set()
        cur: uuid.UUID | None = page_id
        while cur is not None and cur not in seen:
            seen.add(cur)
            if self.mode.get(cur) == "custom":
                return cur
            cur = self.parent.get(cur)
        return None

    def level(self, page_id: uuid.UUID) -> str:
        if self.subject.is_admin:
            return "full"
        if page_id in self._cache:
            return self._cache[page_id]
        src = self.source(page_id)
        level = default_level() if src is None else level_from_entries(self.entries.get(src, []), self.subject)
        self._cache[page_id] = level
        return level

    def is_private(self, page_id: uuid.UUID) -> bool:
        """顶层、自定义权限，且只授权给自己：显示在「私人」分组。"""
        if self.parent.get(page_id) is not None or self.mode.get(page_id) != "custom":
            return False
        entries = self.entries.get(page_id, [])
        return bool(entries) and all(e.subject_type == "user" and e.subject_id == self.subject.user_id for e in entries)


_CHAIN_SQL = text(
    """
    WITH RECURSIVE chain AS (
        SELECT id, parent_id, share_mode, 0 AS depth FROM pages WHERE id = :id
        UNION ALL
        SELECT p.id, p.parent_id, p.share_mode, c.depth + 1 FROM pages p JOIN chain c ON p.id = c.parent_id
        WHERE c.share_mode <> 'custom'
    )
    SELECT id, share_mode FROM chain ORDER BY depth
    """
)


async def source_page(session: AsyncSession, page_id: uuid.UUID) -> uuid.UUID | None:
    rows = (await session.execute(_CHAIN_SQL, {"id": page_id})).all()
    for pid, mode in rows:
        if mode == "custom":
            return pid
    return None


async def page_level(session: AsyncSession, subject: Subject, page_id: uuid.UUID) -> str:
    if subject.is_admin:
        return "full"
    src = await source_page(session, page_id)
    if src is None:
        return default_level()
    entries = list((await session.execute(select(PagePermission).where(PagePermission.page_id == src))).scalars())
    return level_from_entries(entries, subject)


async def require(session: AsyncSession, user: User, page_id: uuid.UUID, required: str) -> str:
    """校验权限，不足时抛出 404（无权查看）或 403（级别不够）。返回实际级别。"""
    level = await page_level(session, await subject_for(session, user), page_id)
    if not at_least(level, "view"):
        raise HTTPException(404, "页面不存在或无权访问")
    if not at_least(level, required):
        raise HTTPException(403, f"需要「{LEVEL_NAMES[required]}」权限")
    return level
