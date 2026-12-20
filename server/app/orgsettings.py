"""组织级设置：管理员在界面中修改，保存在 system_settings 表。

每个接口进程缓存 2 秒（多进程部署时，修改最迟 2 秒后在所有进程生效）。
"""

import time
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import SystemSetting

DEFAULTS: dict[str, Any] = {
    # 防泄密水印：页面上平铺显示访问者姓名、邮箱与日期
    "watermark_enabled": False,
    "watermark_text": "{name} {email} {date}",
    # 双因素认证要求：none / admins / all（仅针对本地账号；企业账号由统一身份系统负责）
    "mfa_required": "none",
    # 对外分享链接
    "share_enabled": True,
    "share_max_days": 0,  # 0 表示不限制有效期
    "share_require_password": False,
    # 授权许可文本（由管理后台上传）
    "license": "",
}

_cache: dict[str, Any] = {}
_loaded_at = 0.0
TTL = 2.0


async def load(session: AsyncSession, *, fresh: bool = False) -> dict[str, Any]:
    global _cache, _loaded_at
    if fresh or time.monotonic() - _loaded_at > TTL:
        rows = (await session.execute(select(SystemSetting))).scalars().all()
        _cache = {**DEFAULTS, **{r.key: r.value for r in rows if r.key in DEFAULTS}}
        _loaded_at = time.monotonic()
    return dict(_cache)


async def get(session: AsyncSession, key: str) -> Any:
    return (await load(session))[key]


async def save(session: AsyncSession, values: dict[str, Any], user_id: uuid.UUID | None) -> dict[str, Any]:
    global _loaded_at
    for key, value in values.items():
        if key not in DEFAULTS:
            continue
        stmt = insert(SystemSetting).values(key=key, value=value, updated_by=user_id)
        stmt = stmt.on_conflict_do_update(index_elements=[SystemSetting.key], set_={"value": value, "updated_by": user_id})
        await session.execute(stmt)
    _loaded_at = 0.0
    return await load(session, fresh=True)


def invalidate() -> None:
    global _loaded_at
    _loaded_at = 0.0
