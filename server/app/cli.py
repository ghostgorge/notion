"""运维命令行。

    python -m app.cli create-admin --email admin@corp.local --name 管理员 --password '******'
    python -m app.cli reset-password --email someone@corp.local --password '******'
    python -m app.cli reindex            # 重新建立全部检索索引（由 worker 在后台完成）
    python -m app.cli reindex --reset    # 更换向量模型 / 维度后：清空向量并按 EMBEDDING_DIM 调整列类型
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import func, select, text, update

from . import semantic
from .config import get_settings
from .db import SessionLocal, engine
from .models import File, PageContent, User
from .security import hash_password


async def _create_admin(email: str, name: str, password: str) -> None:
    async with SessionLocal() as session:
        email = email.strip().lower()
        user = (await session.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()
        if user is None:
            session.add(User(email=email, name=name, password_hash=hash_password(password), role="admin"))
            print(f"已创建管理员 {email}")
        else:
            user.role = "admin"
            user.is_active = True
            user.password_hash = hash_password(password)
            print(f"用户 {email} 已存在，已设为管理员并重置密码")
        await session.commit()
    await engine.dispose()


async def _reset_password(email: str, password: str) -> None:
    async with SessionLocal() as session:
        user = (
            await session.execute(select(User).where(func.lower(User.email) == email.strip().lower()))
        ).scalar_one_or_none()
        if user is None:
            print(f"用户 {email} 不存在", file=sys.stderr)
            sys.exit(1)
        user.password_hash = hash_password(password)
        await session.commit()
        print(f"已重置 {email} 的密码")
    await engine.dispose()


async def _reindex(reset: bool) -> None:
    async with SessionLocal() as session:
        if reset:
            dim = get_settings().embedding_dim
            await session.execute(text("TRUNCATE chunks"))
            await session.execute(text("DROP INDEX IF EXISTS ix_chunks_embedding"))
            await session.execute(text(f"ALTER TABLE chunks ALTER COLUMN embedding TYPE vector({int(dim)})"))
            await session.execute(text("CREATE INDEX ix_chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops)"))
            print(f"已清空检索片段，向量维度设为 {dim}")
        await session.execute(update(PageContent).values(indexed_at=None))
        files = (await session.execute(select(File.id).where(File.page_id.is_not(None), File.extracted_text.is_not(None)))).scalars().all()
        for fid in files:
            await semantic.schedule_file(session, fid)
        queued = await semantic.sweep(session, limit=1_000_000)
        await session.commit()
        print(f"已排队 {queued} 个页面、{len(files)} 个附件，worker 会在后台完成索引")
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-admin")
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="管理员")
    p.add_argument("--password")
    r = sub.add_parser("reset-password")
    r.add_argument("--email", required=True)
    r.add_argument("--password")
    x = sub.add_parser("reindex")
    x.add_argument("--reset", action="store_true")
    args = parser.parse_args()

    if args.cmd == "reindex":
        asyncio.run(_reindex(args.reset))
        return
    password = args.password or getpass.getpass("新密码：")
    if len(password) < 8:
        print("密码至少 8 位", file=sys.stderr)
        sys.exit(1)
    if args.cmd == "create-admin":
        asyncio.run(_create_admin(args.email, args.name, password))
    else:
        asyncio.run(_reset_password(args.email, password))


if __name__ == "__main__":
    main()
