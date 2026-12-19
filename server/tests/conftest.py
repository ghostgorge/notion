"""测试使用一个独立的 PostgreSQL 数据库（默认 weimian_test），每个用例前清空数据。

    TEST_DATABASE_URL=postgresql+asyncpg://weimian:weimian@localhost:5432/weimian_test pytest
"""

import os
import tempfile

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://weimian:weimian@localhost:5432/weimian_test"
)
os.environ["STORAGE_DRIVER"] = "local"
os.environ["STORAGE_LOCAL_DIR"] = tempfile.mkdtemp(prefix="weimian-files-")
os.environ["SECRET_KEY"] = "test-secret-key-test-secret-key-0123456789"
os.environ["AI_ENABLED"] = "false"
os.environ["EMBEDDING_ENABLED"] = "false"
os.environ["EMBEDDING_DIM"] = "64"

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, User  # noqa: E402
from app.security import hash_password  # noqa: E402

ADMIN = {"email": "admin@test.local", "password": "admin-pass-123"}
MEMBER = {"email": "member@test.local", "password": "member-pass-123"}
OTHER = {"email": "other@test.local", "password": "other-pass-123"}


@pytest.fixture(scope="session", autouse=True)
async def _schema():
    # 接口服务对协同服务的内部调用直接走进程内的协同应用
    from app import collab, collab_client

    collab_client.transport = httpx.ASGITransport(app=collab.app)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    # 重新建立连接，让每个连接都注册 vector 类型
    await engine.dispose()
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _clean():
    async with engine.begin() as conn:
        tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    async with SessionLocal() as session:
        session.add(User(email=ADMIN["email"], name="管理员", password_hash=hash_password(ADMIN["password"]), role="admin"))
        session.add(User(email=MEMBER["email"], name="成员", password_hash=hash_password(MEMBER["password"])))
        session.add(User(email=OTHER["email"], name="同事", password_hash=hash_password(OTHER["password"])))
        await session.commit()
    yield


async def _client_for(creds: dict) -> httpx.AsyncClient:
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    resp = await client.post("/api/auth/login", json=creds)
    assert resp.status_code == 200, resp.text
    client.headers["Authorization"] = f"Bearer {resp.json()['token']}"
    return client


@pytest.fixture
async def anon():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.fixture
async def admin():
    client = await _client_for(ADMIN)
    yield client
    await client.aclose()


@pytest.fixture
async def member():
    client = await _client_for(MEMBER)
    yield client
    await client.aclose()


@pytest.fixture
async def other():
    client = await _client_for(OTHER)
    yield client
    await client.aclose()

