"""NexusAI FastAPI application factory."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import (
    a2a_tasks,
    admin,
    agents,
    api_keys,
    auth,
    datasets,
    documents,
    ml,
    rag,
    reports,
    system,
    tools,
)
from app.core.config import get_settings
from app.core.context import actor_var, new_request_id, request_id_var, valid_request_id
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.db.ownership import NotFound
from app.services.audit import audit

log = get_logger("nexus.http")
API = "/api/v1"
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def run_migrations() -> None:
    from pathlib import Path

    from alembic.config import Config

    from alembic import command

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    command.upgrade(cfg, "head")


def check_data_dir() -> None:
    """Fail at startup, with a clear message, if uploads, vectors and models cannot be written."""
    s = get_settings()
    try:
        probe = s.path() / ".write-check"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise RuntimeError(f"NEXUS_DATA_DIR ({s.data_dir}) is not writable: {exc}. On Render, mount the disk at "
                           "this path; the container runs as uid 10001.") from exc


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    from app.services import documents, maintenance

    s = get_settings()
    if s.is_insecure_default and s.env == "production":
        raise RuntimeError("refusing to start in production with default secrets "
                           "(set NEXUS_SECRET_KEY and NEXUS_API_KEY_PEPPER)")
    check_data_dir()
    if s.env != "test":
        run_migrations()
    maintenance.bootstrap_admin()
    recovered = documents.recover_interrupted()
    jobs = maintenance.recover_interrupted_jobs()
    purged = maintenance.purge_retention()
    log.info("startup complete", extra={"data": {"recovered_documents": recovered, "interrupted_jobs": jobs, "retention": purged,
                                                 "llm": s.llm_provider, "embeddings": s.embedding_provider}})
    yield


def create_app() -> FastAPI:
    configure_logging()
    s = get_settings()
    app = FastAPI(title="NexusAI API", version="1.0.0", lifespan=lifespan,
                  description="Evidence-grounded business intelligence: datasets, RAG, ML, agents, MCP and A2A.",
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-API-Key"],
                       expose_headers=["X-Request-ID", "Content-Disposition"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = valid_request_id(request.headers.get("x-request-id")) or new_request_id()
        request_id_var.set(rid)
        actor_var.set("anonymous")
        start = time.perf_counter()
        response = await call_next(request)
        duration = int((time.perf_counter() - start) * 1000)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("X-Frame-Options", "DENY")
        principal = getattr(request.state, "principal", None)
        path = request.url.path
        if principal is not None:
            actor_var.set(principal.label)
        log.info("request", extra={"data": {"method": request.method, "path": path, "status": response.status_code,
                                            "ms": duration}})
        if path.startswith(API) and (request.method in MUTATING or response.status_code in (401, 403, 429)):
            if not path.endswith(("/auth/login", "/auth/register")) or response.status_code >= 400:
                audit("http.denied" if response.status_code in (401, 403, 429) else "http.request", principal,
                      method=request.method, path=path, status_code=response.status_code,
                      client_ip=request.client.host if request.client else None,
                      user_agent=request.headers.get("user-agent"), duration_ms=duration)
        return response

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({"error": {"code": exc.code, "message": exc.message, "request_id": request_id_var.get()}},
                            status_code=exc.status_code)

    @app.exception_handler(NotFound)
    async def not_found(_: Request, exc: NotFound) -> JSONResponse:
        return JSONResponse({"error": {"code": "not_found", "message": str(exc), "request_id": request_id_var.get()}},
                            status_code=404)

    @app.exception_handler(RequestValidationError)
    async def validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errs = [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()[:10]]
        return JSONResponse({"error": {"code": "validation_failed", "message": "request validation failed",
                                       "details": errs, "request_id": request_id_var.get()}}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")
        return JSONResponse({"error": {"code": "internal_error", "message": "internal server error",
                                       "request_id": request_id_var.get()}}, status_code=500)

    for r in (system, auth, api_keys, admin, datasets, documents, rag, ml, agents, reports, tools, a2a_tasks):
        app.include_router(r.router, prefix=API)
    return app


app = create_app()
