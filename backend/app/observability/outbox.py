"""Telemetry outbox for durable MLflow delivery and bounded repair exports."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from uuid import UUID

from app.config import config
from app.db.repository import add_telemetry_outbox, get_pending_telemetry, update_telemetry_status
from app.observability.mlflow_client import get_mlflow_tracker

MAX_DELIVERY_ATTEMPTS = 3


class TelemetryOutbox:
    """Background worker for telemetry delivery."""

    def __init__(self) -> None:
        self.running = False
        self.thread: threading.Thread | None = None
        self.interval = 5  # seconds
        self.wake = threading.Event()
        self.process: subprocess.Popen[bytes] | None = None
        self.lock = threading.Lock()

    def start(self) -> None:
        """Start the outbox worker."""
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        """Stop the outbox worker."""
        self.running = False
        self.wake.set()
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.kill()
        if self.thread:
            self.thread.join(timeout=10)
            if self.thread.is_alive():
                raise RuntimeError("Telemetry exporter did not stop")

    def _run(self) -> None:
        while self.running:
            self.wake.clear()
            try:
                self._process_batch()
            except Exception:
                logging.getLogger(__name__).exception("Outbox processing failed")
            self.wake.wait(self.interval)

    # Bounded controller cases are covered by integration tests.
    def _process_batch(self) -> None:  # noqa: PLR0912, PLR0915
        if not config.mlflow.enabled:
            return

        pending = get_pending_telemetry(limit=20)
        for entry in pending:
            payload: dict[str, Any] = {}
            if not self.running:
                break
            try:
                payload = json.loads(entry["payload_json"])
                event_type = payload.get("type")

                if event_type == "repair_export":
                    job_id = str(UUID(payload["job_id"]))
                    directory = config.artifact_dir / job_id
                    env = dict(
                        os.environ,
                        APP_DB_PATH=str(config.db_path.resolve()),
                        APP_ARTIFACT_DIR=str(config.artifact_dir.resolve()),
                        APP_WORKSPACE_DIR=str(config.workspace_dir.resolve()),
                        AUTOFIX_TELEMETRY_MANAGED="1",
                    )
                    with (directory / "upload.log").open("a", encoding="utf-8") as log:
                        with self.lock:
                            if not self.running:
                                break
                            self.process = subprocess.Popen(
                                [
                                    sys.executable,
                                    "-m",
                                    "app.observability.repair",
                                    "--upload",
                                    str(directory.resolve()),
                                ],
                                cwd=Path(__file__).resolve().parents[2],
                                env=env,
                                stdout=log,
                                stderr=subprocess.STDOUT,
                            )
                        try:
                            code = self.process.wait(timeout=60)
                        except subprocess.TimeoutExpired:
                            self.process.kill()
                            self.process.wait()
                            code = 1
                        finally:
                            with self.lock:
                                self.process = None
                    if not self.running:
                        break
                    if code:
                        raise RuntimeError(
                            "Repair exporter failed or exceeded its 60-second deadline"
                        )
                    status = json.loads((directory / "telemetry-status.json").read_text())
                    if status.get("status") != "synced":
                        raise RuntimeError("Exporter did not verify delivery")
                    update_telemetry_status(entry["id"], "synced", status.get("run_id"))
                    continue

                tracker = get_mlflow_tracker()
                if not tracker.is_ready() and not tracker.initialize():
                    raise RuntimeError("MLflow unavailable")

                if event_type == "job_start":
                    run_id = tracker.log_job_start(
                        UUID(payload["job_id"]),
                        payload["mode"],
                        payload["variant"],
                        payload["config"],
                    )
                    if run_id:
                        update_telemetry_status(entry["id"], "synced", run_id)
                    else:
                        update_telemetry_status(entry["id"], "failed", None)

                elif event_type == "attempt":
                    run_id = payload.get("mlflow_run_id")
                    if not run_id:
                        raise ValueError("Missing remote MLflow run ID")
                    if run_id:
                        delivered = tracker.log_attempt(
                            run_id,
                            payload["attempt"],
                            payload["diff_hash"],
                            payload["test_result"],
                            payload["tokens"],
                            payload["latency_ms"],
                        )
                        if not delivered:
                            raise RuntimeError("MLflow delivery returned failure")
                        update_telemetry_status(entry["id"], "synced", run_id)

                elif event_type == "job_end":
                    run_id = payload.get("mlflow_run_id")
                    if not run_id:
                        raise ValueError("Missing remote MLflow run ID")
                    if run_id:
                        delivered = tracker.log_job_end(
                            run_id,
                            payload["outcome"],
                            payload["attempts"],
                            payload.get("final_diff_hash"),
                        )
                        if not delivered:
                            raise RuntimeError("MLflow delivery returned failure")
                        update_telemetry_status(entry["id"], "synced", run_id)

                else:
                    update_telemetry_status(entry["id"], "failed", None)

            except Exception as e:
                logging.getLogger(__name__).warning(
                    "Telemetry entry %s: %s", entry["id"], config.mlflow.safe_error(e)
                )
                exhausted = entry["retry_count"] >= MAX_DELIVERY_ATTEMPTS - 1
                update_telemetry_status(entry["id"], "failed" if exhausted else "pending", None)
                if payload.get("type") == "repair_export":
                    # Deferred SDK, platform or service import avoids eager cycles.
                    from app.observability.repair import persist_status  # noqa: PLC0415

                    directory = config.artifact_dir / str(UUID(payload["job_id"]))
                    try:
                        previous = json.loads((directory / "telemetry-status.json").read_text())
                    except (OSError, ValueError):
                        previous = {}
                    persist_status(
                        payload["job_id"],
                        directory,
                        {
                            **previous,
                            "status": "failed" if exhausted else "pending",
                            "errors": [config.mlflow.safe_error(e)],
                        },
                    )


# Singleton
_outbox: TelemetryOutbox | None = None


def get_outbox() -> TelemetryOutbox:
    # Module owns a single lazily initialized service instance.
    global _outbox  # noqa: PLW0603
    if _outbox is None:
        _outbox = TelemetryOutbox()
    return _outbox


def queue_telemetry(job_id: UUID | str, payload: dict[str, Any]) -> None:
    """Queue telemetry for async delivery."""
    add_telemetry_outbox(job_id, payload)
    get_outbox().wake.set()
