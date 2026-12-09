"""MLflow client for Databricks tracking."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

import mlflow
from mlflow.tracking import MlflowClient

from app.config import config


class MLflowTracker:
    """Manages MLflow tracking with Databricks."""

    def __init__(self) -> None:
        self.enabled = config.mlflow.enabled
        self.client: MlflowClient | None = None
        self._initialized = False
        self.last_error: str | None = None

    def initialize(self) -> bool:
        """Initialize MLflow connection."""
        if not self.enabled:
            return False

        if config.mlflow.missing_credentials():
            self.last_error = "Missing environment variables: " + ", ".join(
                config.mlflow.missing_credentials()
            )
            return False

        try:
            config.mlflow.configure_environment()
            mlflow.set_tracking_uri(config.mlflow.tracking_uri)
            self.client = MlflowClient(tracking_uri=config.mlflow.tracking_uri)
            assert config.mlflow.experiment_id is not None
            self.client.get_experiment(config.mlflow.experiment_id)
            self._initialized = True
            self.last_error = None
            return True
        except Exception as e:
            self._initialized = False
            self.last_error = config.mlflow.safe_error(e)
            return False

    def is_ready(self) -> bool:
        return self._initialized and self.client is not None

    @contextmanager
    def run(self, run_name: str, tags: dict[str, str] | None = None) -> Iterator[Any]:
        """Context manager for an MLflow run."""
        if not self.is_ready():
            yield None
            return

        run = mlflow.start_run(
            run_name=run_name, tags=tags or {}, experiment_id=config.mlflow.experiment_id
        )
        try:
            yield run
        finally:
            mlflow.end_run()

    def log_metrics(self, run_id: str, metrics: dict[str, float]) -> bool:
        """Log metrics to a run."""
        if not self.is_ready():
            return False
        assert self.client is not None
        try:
            for key, value in metrics.items():
                self.client.log_metric(run_id, key, value)
            return True
        except Exception:
            return False

    def log_params(self, run_id: str, params: dict[str, Any]) -> bool:
        """Log parameters to a run."""
        if not self.is_ready():
            return False
        assert self.client is not None
        try:
            for key, value in params.items():
                self.client.log_param(run_id, key, str(value))
            return True
        except Exception:
            return False

    def log_artifact(self, run_id: str, path: str, artifact_path: str | None = None) -> bool:
        """Log an artifact to a run."""
        if not self.is_ready():
            return False
        assert self.client is not None
        try:
            self.client.log_artifact(run_id, path, artifact_path)
            return True
        except Exception:
            return False

    def log_job_start(
        self, job_id: UUID, mode: str, variant: str, job_config: dict[str, Any]
    ) -> str | None:
        """Log job start and return run_id."""
        if not self.is_ready():
            return None

        tags = {
            "job_id": str(job_id),
            "mode": mode,
            "variant": variant,
            "gemini_model": config.gemini_model,
        }

        with self.run(f"autofix-{mode}-{variant}-{str(job_id)[:8]}", tags) as run:
            if run:
                self.log_params(
                    run.info.run_id,
                    {
                        "max_attempts": job_config.get(
                            "max_repair_attempts", config.agent.max_repair_attempts
                        ),
                        "max_tool_calls": job_config.get(
                            "max_tool_calls", config.agent.max_tool_calls
                        ),
                        "max_llm_calls": job_config.get(
                            "max_llm_calls", config.agent.max_llm_calls
                        ),
                    },
                )
                return str(run.info.run_id)
        return None

    # Stable controller/persistence interface.
    def log_attempt(  # noqa: PLR0913, PLR0917
        self,
        run_id: str,
        attempt: int,
        diff_hash: str,
        test_result: dict[str, Any],
        tokens: dict[str, Any],
        latency_ms: int,
    ) -> bool:
        """Log a patch attempt."""
        if not self.is_ready():
            return False

        prefix = f"attempt_{attempt}_"
        metrics = {
            f"{prefix}latency_ms": latency_ms,
            f"{prefix}passed": test_result.get("passed", 0),
            f"{prefix}failed": test_result.get("failed", 0),
            f"{prefix}errors": test_result.get("errors", 0),
            f"{prefix}meaningful_pass": 1.0 if test_result.get("meaningful_pass") else 0.0,
        }
        metrics.update({f"{prefix}{k}": v for k, v in tokens.items()})

        return self.log_metrics(run_id, metrics)

    def log_job_end(
        self, run_id: str, outcome: str, attempts: int, final_diff_hash: str | None
    ) -> bool:
        """Log job completion."""
        if not self.is_ready():
            return False

        return self.log_metrics(
            run_id,
            {
                "final_outcome": 1.0 if outcome == "tests_passed" else 0.0,
                "total_attempts": attempts,
                "has_final_diff": 1.0 if final_diff_hash else 0.0,
            },
        )


# Singleton
_mlflow_tracker: MLflowTracker | None = None


def get_mlflow_tracker() -> MLflowTracker:
    # Module owns a single lazily initialized service instance.
    global _mlflow_tracker  # noqa: PLW0603
    if _mlflow_tracker is None:
        _mlflow_tracker = MLflowTracker()
        _mlflow_tracker.initialize()
    return _mlflow_tracker


def flush_telemetry_outbox() -> None:
    """Process pending telemetry outbox entries."""
    # Deferred SDK, platform or service import avoids eager cycles.
    from app.observability.outbox import get_outbox  # noqa: PLC0415

    outbox = get_outbox()
    outbox.wake.set()
