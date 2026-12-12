"""LGOS FastAPI application (modular monolith)."""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import models  # noqa: F401  (registers all tables)
from app.advisor.api import router as advisor_router
from app.analytics.api import router as analytics_router
from app.companies.ops_api import router as company_ops_router
from app.config import get_settings
from app.core.api import router as core_router
from app.core.service import bootstrap
from app.dashboard.api import router as dashboard_router
from app.db import init_engine, session_factory
from app.domain_api import companies, finance, hr, projects, services
from app.hr.ops_api import router as hr_ops_router
from app.judiciary.api import public as judiciary_public
from app.judiciary.api import router as judiciary_router
from app.memory.api import router as memory_router
from app.ops.api import router as ops_router
from app.org.api import router as org_router
from app.oversight.api import public as oversight_public
from app.oversight.api import router as oversight_router
from app.police.api import router as police_router
from app.portal.admin_api import router as portal_admin_router
from app.portal.api import router as portal_router
from app.procurement.api import router as procurement_router
from app.reports.api import router as reports_router
from app.restructuring.api import router as restructuring_router
from app.search.api import router as search_router
from app.simulator.api import router as simulator_router
from app.workflow.api import router as workflow_router

VERSION = "1.1.0-demo"
log = logging.getLogger("lgos")


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        d = {"ts": self.formatTime(r, "%Y-%m-%dT%H:%M:%S"), "level": r.levelname, "logger": r.name, "msg": r.getMessage()}
        for k in ("request_id", "path", "method", "status", "ms", "user_id"):
            if hasattr(r, k):
                d[k] = getattr(r, k)
        if r.exc_info:
            d["exc"] = self.formatException(r.exc_info)
        return json.dumps(d, ensure_ascii=False)


def configure_logging(level: str, as_json: bool) -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter() if as_json else logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)


def create_app(database_url: str | None = None) -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level, s.json_logs)
    init_engine(database_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        with session_factory()() as db:
            bootstrap(db)  # sync permission catalogue and module states (idempotent)
        yield

    app = FastAPI(title="LGOS – Local Government Operating System", version=VERSION, lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)

    if s.cors_list:
        app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_credentials=True,
                           allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                           allow_headers=["Content-Type", "X-CSRF-Token"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error", extra={"request_id": rid, "path": request.url.path})
            response = JSONResponse({"detail": "Internal error", "request_id": rid}, status_code=500)
        ms = round((time.perf_counter() - start) * 1000, 1)
        response.headers["X-Request-ID"] = rid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/docs"):
            response.headers.setdefault("Cache-Control", "no-store")
        if not request.url.path.startswith(("/healthz", "/readyz")):
            log.info("request", extra={"request_id": rid, "path": request.url.path, "method": request.method,
                                       "status": response.status_code, "ms": ms})
        return response

    # company_ops_router before `companies` so its literal paths win over /api/companies/{id}
    for r in (core_router, org_router, restructuring_router, simulator_router, memory_router, ops_router,
              dashboard_router, advisor_router, hr_ops_router, hr, finance, services, projects, company_ops_router, companies,
              workflow_router, portal_router, portal_admin_router, procurement_router, oversight_router, oversight_public,
              police_router, judiciary_router, judiciary_public, reports_router, analytics_router, search_router):
        app.include_router(r)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok", "version": VERSION}

    @app.get("/readyz", include_in_schema=False)
    def readyz():
        try:
            with session_factory()() as db:
                db.execute(text("SELECT 1"))
                postgis = db.execute(text("SELECT postgis_lib_version()")).scalar()
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"status": "unavailable", "error": type(e).__name__}, status_code=503)
        return {"status": "ready", "postgis": postgis, "version": VERSION}

    return app


app = create_app()
