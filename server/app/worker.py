"""后台任务进程（docker compose 中的 worker 服务）。

  python -m app.worker

从 jobs 表认领任务（FOR UPDATE SKIP LOCKED，可多副本并行），失败按指数退避重试；
另外每小时清理过期的任务、推送记录和审计日志。
"""

import asyncio
import hashlib
import hmac
import json
import logging
import signal
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import automations, events, fileproc, metrics, semantic
from .config import get_settings
from .db import SessionLocal
from .models import AuditLog, File, Job, LoginThrottle, Page, Webhook, WebhookDelivery

log = logging.getLogger("weimian.worker")

Handler = Callable[[AsyncSession, dict], Awaitable[None]]
STALE_AFTER = timedelta(minutes=45)


# ------------------------------------------------------------------ 任务处理


async def _file_process(session: AsyncSession, payload: dict) -> None:
    record = await session.get(File, uuid.UUID(payload["file_id"]))
    if record is None:
        return
    await fileproc.process(session, record)
    if record.page_id is not None and record.status == "done":
        page = await session.get(Page, record.page_id)
        await events.emit(session, "file.processed", page_id=record.page_id, data={
            "id": str(record.id), "name": record.name, "mime": record.mime, "page_id": str(record.page_id),
            "page_title": page.title if page else "", "text_source": record.text_source,
            "text_length": len(record.extracted_text or ""),
        })
    if record.page_id is not None and record.extracted_text:
        await semantic.schedule_file(session, record.id)
    await session.commit()


async def _file_failed(session: AsyncSession, payload: dict, error: str) -> None:
    await session.execute(update(File).where(File.id == uuid.UUID(payload["file_id"])).values(
        status="failed", error=error[:2000], processed_at=datetime.now(UTC)))


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


async def _webhook_deliver(session: AsyncSession, payload: dict) -> None:
    delivery = await session.get(WebhookDelivery, uuid.UUID(payload["delivery_id"]))
    if delivery is None or delivery.status == "success":
        return
    hook = await session.get(Webhook, delivery.webhook_id)
    if hook is None or not hook.enabled:
        delivery.status = "failed"
        delivery.response_body = "Webhook 已停用"
        await session.commit()
        return
    if not events.url_allowed(hook.url):
        delivery.status = "failed"
        delivery.response_body = "推送地址不在允许范围内"
        await session.commit()
        return
    body = json.dumps({**delivery.payload, "delivery_id": str(delivery.id)}, ensure_ascii=False).encode()
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "weimian-webhook/1.0",
        "X-Weimian-Event": delivery.event,
        "X-Weimian-Delivery": str(delivery.id),
        "X-Weimian-Timestamp": ts,
        "X-Weimian-Signature": sign(hook.secret, ts, body),
    }
    delivery.attempts = (delivery.attempts or 0) + 1
    try:
        async with httpx.AsyncClient(timeout=15, transport=webhook_transport) as client:
            resp = await client.post(hook.url, content=body, headers=headers)
        delivery.response_status = resp.status_code
        delivery.response_body = resp.text[:2000]
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        if delivery.response_body is None:
            delivery.response_body = str(exc)[:2000]
        await session.commit()
        raise
    delivery.status = "success"
    delivery.delivered_at = datetime.now(UTC)
    await session.commit()


async def _webhook_failed(session: AsyncSession, payload: dict, error: str) -> None:
    await session.execute(update(WebhookDelivery).where(WebhookDelivery.id == uuid.UUID(payload["delivery_id"])).values(status="failed"))


async def _index_page(session: AsyncSession, payload: dict) -> None:
    await semantic.index_page(session, uuid.UUID(payload["page_id"]))
    await session.commit()


async def _index_file(session: AsyncSession, payload: dict) -> None:
    await semantic.index_file(session, uuid.UUID(payload["file_id"]))
    await session.commit()


HANDLERS: dict[str, Handler] = {
    "index.page": _index_page,
    "index.file": _index_file,
    "file.process": _file_process,
    "webhook.deliver": _webhook_deliver,
    "automation.run": automations.handle,
}
ON_FAILURE: dict[str, Callable[[AsyncSession, dict, str], Awaitable[None]]] = {
    "file.process": _file_failed,
    "webhook.deliver": _webhook_failed,
}
# 测试中替换为 MockTransport
webhook_transport: httpx.AsyncBaseTransport | None = None


def register(type_: str, handler: Handler, on_failure=None) -> None:
    HANDLERS[type_] = handler
    if on_failure:
        ON_FAILURE[type_] = on_failure


# ------------------------------------------------------------------ 调度


async def claim(types: list[str] | None = None) -> Job | None:
    async with SessionLocal() as session:
        cond = "status = 'queued' AND run_at <= now()"
        params: dict = {}
        if types:
            cond += " AND type = ANY(:types)"
            params["types"] = types
        row = (await session.execute(text(f"""
            UPDATE jobs SET status = 'running', locked_at = now(), attempts = attempts + 1
            WHERE id = (SELECT id FROM jobs WHERE {cond} ORDER BY run_at LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING id
        """), params)).first()
        await session.commit()
        if row is None:
            return None
        return await session.get(Job, row[0])


def backoff(attempts: int) -> float:
    return min(30 * 2 ** (attempts - 1), 3600)


async def execute(job: Job) -> bool:
    handler = HANDLERS.get(job.type)
    error = None
    if handler is None:
        error = f"未知的任务类型：{job.type}"
    else:
        started = time.perf_counter()
        try:
            async with SessionLocal() as session:
                await handler(session, job.payload)
                await session.commit()
        except Exception as exc:  # noqa: BLE001
            log.warning("job %s (%s) attempt %s failed: %s", job.id, job.type, job.attempts, exc)
            error = f"{type(exc).__name__}: {exc}"[:4000]
        metrics.JOB_SECONDS.labels(job.type).observe(time.perf_counter() - started)
    metrics.JOBS.labels(job.type, "ok" if error is None else "error").inc()
    async with SessionLocal() as session:
        now = datetime.now(UTC)
        if error is None:
            await session.execute(update(Job).where(Job.id == job.id).values(status="done", finished_at=now, last_error=None))
        elif job.attempts < job.max_attempts and handler is not None:
            await session.execute(update(Job).where(Job.id == job.id).values(
                status="queued", run_at=now + timedelta(seconds=backoff(job.attempts)), last_error=error, locked_at=None))
        else:
            await session.execute(update(Job).where(Job.id == job.id).values(status="failed", finished_at=now, last_error=error))
            if job.type in ON_FAILURE:
                try:
                    await ON_FAILURE[job.type](session, job.payload, error)
                except Exception:  # noqa: BLE001
                    log.exception("failure hook for job %s", job.id)
        await session.commit()
    return error is None


async def run_pending(types: list[str] | None = None, limit: int = 1000) -> int:
    """依次处理所有到期任务（测试与命令行使用）。"""
    n = 0
    while n < limit:
        job = await claim(types)
        if job is None:
            break
        await execute(job)
        n += 1
    return n


async def maintenance() -> None:
    s = get_settings()
    now = datetime.now(UTC)
    async with SessionLocal() as session:
        # 认领后进程崩溃的任务重新排队
        await session.execute(update(Job).where(Job.status == "running", Job.locked_at < now - STALE_AFTER).values(status="queued", locked_at=None))
        await session.execute(delete(Job).where(Job.status == "done", Job.finished_at < now - timedelta(days=7)))
        await session.execute(delete(Job).where(Job.status == "failed", Job.finished_at < now - timedelta(days=30)))
        await session.execute(delete(WebhookDelivery).where(WebhookDelivery.created_at < now - timedelta(days=30)))
        # 过期的登录失败计数
        await session.execute(delete(LoginThrottle).where(
            LoginThrottle.window_start < now - timedelta(days=1),
            (LoginThrottle.locked_until.is_(None)) | (LoginThrottle.locked_until < now)))
        if s.audit_retention_days > 0:
            await session.execute(delete(AuditLog).where(AuditLog.at < now - timedelta(days=s.audit_retention_days)))
        await session.commit()


async def main() -> None:
    s = get_settings()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    log.info("worker started, concurrency=%s, embedding=%s, tools: tesseract=%s ffmpeg=%s pdftoppm=%s",
             s.worker_concurrency, s.embedding_enabled, fileproc.has_tool("tesseract"), fileproc.has_tool("ffmpeg"), fileproc.has_tool("pdftoppm"))

    async def lane() -> None:
        while not stop.is_set():
            try:
                job = await claim()
            except Exception:  # noqa: BLE001  数据库暂时不可用
                log.exception("claim failed")
                job = None
            if job is None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1.0)
                except TimeoutError:
                    pass
                continue
            await execute(job)

    async def index_sweep() -> None:
        # 每 5 分钟补齐检索索引（新建 / 修改后漏排的页面、尚未向量化的片段）
        while not stop.is_set():
            try:
                async with SessionLocal() as session:
                    n = await semantic.sweep(session)
                    await session.commit()
                if n:
                    log.info("index sweep queued %s pages", n)
            except Exception:  # noqa: BLE001
                log.exception("index sweep failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=300)
            except TimeoutError:
                pass

    async def housekeeping() -> None:
        while not stop.is_set():
            try:
                await maintenance()
            except Exception:  # noqa: BLE001
                log.exception("maintenance failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=3600)
            except TimeoutError:
                pass

    await asyncio.gather(*(lane() for _ in range(max(1, s.worker_concurrency))), housekeeping(), index_sweep())
    log.info("worker stopped")


if __name__ == "__main__":
    from . import logs

    logs.setup(get_settings().log_format)
    if get_settings().worker_metrics_port:
        from prometheus_client import start_http_server

        start_http_server(get_settings().worker_metrics_port)
    asyncio.run(main())
