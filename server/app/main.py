import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .bootstrap import ensure_admin
from .config import get_settings
from .db import SessionLocal, engine
from .routers import (
    ai, assistant, auth, comments, databases, files, groups, integrations, knowledge, pages, rules, transfer, users, versions,
)
from .storage import get_storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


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

for module in (auth, users, groups, pages, databases, rules, comments, versions, transfer, files, integrations, ai, assistant, knowledge):
    app.include_router(module.router)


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
    }
