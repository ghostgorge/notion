"""运维命令行。

    python -m app.cli create-admin --email admin@corp.local --name 管理员 --password '******'
    python -m app.cli reset-password --email someone@corp.local --password '******'
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import func, select

from .db import SessionLocal, engine
from .models import User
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
    args = parser.parse_args()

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
