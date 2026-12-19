"""后台任务队列：基于 PostgreSQL 的 jobs 表（无需额外部署消息队列）。

接口服务在业务事务里 enqueue（与业务数据同时提交），worker 容器用
SELECT ... FOR UPDATE SKIP LOCKED 认领任务，支持多副本并行与失败重试。
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from .models import Job


def enqueue(session: AsyncSession, type_: str, payload: dict, *, delay: float = 0, max_attempts: int = 3) -> Job:
    job = Job(
        type=type_,
        payload=payload,
        status="queued",
        attempts=0,
        max_attempts=max_attempts,
        run_at=datetime.now(UTC) + timedelta(seconds=delay),
    )
    session.add(job)
    return job
