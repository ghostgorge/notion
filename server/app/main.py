import logging
from contextlib import asynccontextmanager

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from . import logs, metrics, orgsettings
from .bootstrap import ensure_admin
from .config import get_settings
from .db import SessionLocal, engine
from .models import Job, User
from .passwords import policy_text
from .routers import (
    admin, ai, assistant, auth, comments, databases, files, groups, integrations, knowledge, pages, rules, shares,
    transfer, users, versions,
)
from .security import SecurityHeadersMiddleware
from .storage import get_storage

logs.setup(get_settings().log_format)


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with SessionLocal() as session:
        try:
            await ensure_admin(session)
        except IntegrityError:
            # 多个 worker 同时启动时，只有一个能创建成功
            await session.rollback()
    yield
    await engine.dispose()


app = FastAPI(title=f"{get_settings().app_name} API", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")

for module in (auth, users, groups, pages, databases, rules, comments, versions, transfer, files, integrations, ai,
               assistant, knowledge, admin, shares):
    app.include_router(module.router)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(metrics.MetricsMiddleware)


@app.get("/metrics", include_in_schema=False)
async def prometheus_metrics(request: Request):
    """Prometheus 抓取地址。不经过 Nginx 对外暴露，只在容器网络内访问。"""
    token = get_settings().metrics_token
    if token and request.headers.get("authorization", "") != f"Bearer {token}":
        return Response(status_code=401)
    extra: list[str] = []
    try:
        async with SessionLocal() as session:
            jobs = (await session.execute(select(Job.status, func.count()).group_by(Job.status))).all()
            oldest = await session.scalar(select(func.min(Job.run_at)).where(Job.status == "queued"))
            active = await session.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True)))
            recent = await session.scalar(select(func.count()).select_from(User).where(
                User.last_login_at > datetime.now(UTC) - timedelta(days=1)))
        extra += metrics.gauge_lines("weimian_jobs", "后台任务队列（按状态）", [({"status": s}, n) for s, n in jobs])
        lag = max(0.0, (datetime.now(UTC) - oldest).total_seconds()) if oldest else 0.0
        extra += metrics.gauge_lines("weimian_job_queue_lag_seconds", "最早排队任务的等待时长", [({}, lag)])
        extra += metrics.gauge_lines("weimian_users_active", "启用的账号数", [({}, active or 0)])
        extra += metrics.gauge_lines("weimian_users_login_24h", "24 小时内登录过的账号数", [({}, recent or 0)])
        extra += metrics.gauge_lines("weimian_database_up", "数据库是否可用", [({}, 1)])
    except Exception:  # noqa: BLE001
        extra += metrics.gauge_lines("weimian_database_up", "数据库是否可用", [({}, 0)])
    return Response(metrics.render(extra), media_type=metrics.CONTENT_TYPE)


@app.get("/api/health")
async def health():
    checks = {}
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"error: {exc}"
    try:
        await get_storage().ping()
        checks["storage"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["storage"] = f"error: {exc}"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "degraded", **checks}, status_code=200 if ok else 503)


@app.get("/api/config")
async def public_config():
    s = get_settings()
    return {
        "app_name": s.app_name,
        "ai_enabled": s.ai_enabled,
        "max_upload_mb": s.max_upload_mb,
        "ldap_enabled": s.ldap_enabled,
        "oidc_enabled": s.oidc_enabled,
        "oidc_button_text": s.oidc_button_text,
        "asr_enabled": s.asr_enabled,
        "ocr_enabled": s.ocr_enabled,
        "semantic_search": s.embedding_enabled,
        "version": s.app_version,
        "password_policy": policy_text(),
    }


@app.get("/api/org")
async def org_config():
    """登录后前端需要的组织级设置（水印、分享开关）。"""
    async with SessionLocal() as session:
        v = await orgsettings.load(session)
    return {
        "watermark_enabled": v["watermark_enabled"], "watermark_text": v["watermark_text"],
        "share_enabled": v["share_enabled"], "share_max_days": v["share_max_days"],
        "share_require_password": v["share_require_password"], "mfa_required": v["mfa_required"],
    }
