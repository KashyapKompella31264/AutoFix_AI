"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import benchmarks, health, jobs
from app.config import config
from app.db.connection import init_db, transaction, worker_lease
from app.db.repository import emit_event
from app.domain.schemas import EventType
from app.jobs.queue import get_job_queue
from app.jobs.worker import fail_job
from app.observability.outbox import get_outbox
from app.security import DeploymentGuard


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Startup
    config.validate_deployment()
    init_db()
    if config.demo_mode:
        with transaction() as conn:
            unsafe = conn.execute(
                "SELECT id FROM jobs WHERE status IN ('queued','running') "
                "AND (repo IS NULL OR repo!='builtin:off-by-one')"
            ).fetchone()
        if unsafe:
            raise RuntimeError(
                "Demo startup refused: pending non-fixture work. Use a separate demo database."
            )
    with worker_lease():
        # Never replay a running job after a crash: that could repeat paid/provider calls.
        with transaction() as conn:
            interrupted = conn.execute("SELECT id FROM jobs WHERE status='running'").fetchall()
            conn.execute(
                "UPDATE jobs SET status='failed', outcome='infrastructure_error', "
                "error_code='INTERRUPTED', finished_at=datetime('now') WHERE "
                "status='running'"
            )
        for row in interrupted:
            emit_event(row["id"], EventType.FAILED, {"error": "INTERRUPTED"})

        outbox = get_outbox()
        outbox.start()
        worker = get_job_queue()
        worker.start()
        # Queued work has never executed; recover durable submissions after a crash.
        with transaction() as conn:
            queued = conn.execute(
                "SELECT id FROM jobs WHERE status='queued' ORDER BY created_at"
            ).fetchall()
        for row in queued:
            if not worker.enqueue(row["id"]):
                fail_job(row["id"], RuntimeError("Queue recovery capacity exceeded"))
        try:
            yield
        finally:
            try:
                await asyncio.to_thread(worker.stop)
            finally:
                await asyncio.to_thread(outbox.stop)


app = FastAPI(
    title="AutoFix AI",
    description="Autonomous Python software repair agent",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None if config.deployment_mode else "/docs",
    redoc_url=None if config.deployment_mode else "/redoc",
    openapi_url=None if config.deployment_mode else "/openapi.json",
)

# Auth guard is inside CORS so rejection responses still carry allowed CORS headers.
app.add_middleware(DeploymentGuard)

# Explicit CORS allowlist
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
)

# Include routers
app.include_router(health.router)
app.include_router(jobs.router)
app.include_router(benchmarks.router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"name": "AutoFix AI", "version": "0.1.0", "status": "running"}


@app.get("/healthz")
async def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/api/deployment")
async def deployment_settings() -> dict[str, object]:
    return {
        "demo_mode": config.demo_mode,
        "trusted_fixtures": ["off-by-one"] if config.demo_mode else [],
    }
