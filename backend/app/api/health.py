"""Health check endpoint."""

import asyncio
import subprocess
import sys

from fastapi import APIRouter
from pydantic import BaseModel

from app.config import config
from app.domain.schemas import HealthResponse
from app.observability.mlflow_client import MLflowTracker
from app.sandbox.health import check_docker

router = APIRouter(prefix="/api/health", tags=["health"])


class ComponentCheck(BaseModel):
    name: str
    ok: bool
    detail: str | None = None


@router.get("", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Check system readiness without exposing secrets."""
    checks = {}

    # Python version
    checks["python"] = sys.version_info >= (3, 11)

    # Git available
    try:
        subprocess.run(["git", "--version"], capture_output=True, check=True, timeout=5)
        checks["git"] = True
    except Exception:
        checks["git"] = False

    details = await asyncio.to_thread(check_docker)
    checks["docker"] = details["docker"]["ok"]
    checks["sandbox_image"] = details["sandbox_image"]["ok"]

    # Gemini config present
    checks["gemini"] = bool(config.gemini_api_key)

    # MLflow config
    tracker = MLflowTracker()
    checks["mlflow"] = await asyncio.to_thread(tracker.initialize)
    details["mlflow"] = {
        "ok": checks["mlflow"],
        "status": (
            "Connected"
            if checks["mlflow"]
            else "Disabled"
            if not config.mlflow.enabled
            else "Not configured"
            if config.mlflow.missing_credentials()
            else "Connection failed"
        ),
        "detail": (
            "Remote experiment read verified; upload capabilities require scripts/test_mlflow.py"
            if checks["mlflow"]
            else tracker.last_error or "Tracking disabled"
        ),
    }
    details["gemini"] = {
        "ok": checks["gemini"],
        "status": "Configured" if checks["gemini"] else "Not configured",
        "detail": "Credential presence only; provider request not performed",
    }

    # Config summary (no secrets)
    config_summary = {
        "max_concurrent_jobs": config.agent.max_concurrent_jobs,
        "max_repair_attempts": config.agent.max_repair_attempts,
        "max_tool_calls": config.agent.max_tool_calls,
        "max_llm_calls": config.agent.max_llm_calls,
        "job_timeout_seconds": config.agent.job_timeout,
        "test_timeout_seconds": config.sandbox.test_timeout,
        "sandbox_memory": config.sandbox.memory,
        "sandbox_cpus": config.sandbox.cpus,
        "gemini_model": config.gemini_model,
        "mlflow_enabled": config.mlflow.enabled,
    }

    return HealthResponse(
        python=checks["python"],
        git=checks["git"],
        docker=checks["docker"],
        gemini=checks["gemini"],
        mlflow=checks["mlflow"],
        sandbox_image=checks["sandbox_image"],
        config=config_summary,
        details=details,
    )
