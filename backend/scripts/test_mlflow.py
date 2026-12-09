#!/usr/bin/env python
"""Real Databricks round-trips using the application's shared configuration."""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import config
from app.observability.mlflow_client import MLflowTracker


def verify_trace() -> int:
    """Run in a child process with a 60-second deadline, including flush/readback."""
    import mlflow  # noqa: PLC0415 - SDK loads only in the bounded exporter child.

    settings = config.mlflow
    try:
        settings.configure_environment()
        mlflow.set_tracking_uri(settings.tracking_uri)
        mlflow.set_experiment(experiment_id=settings.experiment_id)

        @mlflow.trace(name="synthetic_tool", span_type="TOOL")
        def synthetic_tool():
            return "synthetic tool result"

        @mlflow.trace(name="synthetic_agent", span_type="CHAIN")
        def synthetic_agent():
            return synthetic_tool()

        synthetic_agent()
        trace_id = mlflow.get_last_active_trace_id()
        print(f"trace_id={trace_id}", flush=True)
        assert trace_id, "No trace ID returned"
        mlflow.flush_trace_async_logging()
        trace = mlflow.tracking.MlflowClient(tracking_uri=settings.tracking_uri).get_trace(trace_id)
        names = {span.name for span in trace.data.spans}
        assert {"synthetic_agent", "synthetic_tool"} <= names, f"Missing expected spans: {names}"
        # UC-backed traces may omit experiment_id; preserve the explicit configured destination.
        if trace.info.experiment_id is not None:
            assert str(trace.info.experiment_id) == str(settings.experiment_id), "Wrong experiment"
        print(f"PASS: Remote trace read back; spans={sorted(names)}", flush=True)
        return 0
    except Exception as error:
        print("FAIL: " + settings.safe_error(error), flush=True)
        return 1


def verify_artifact(client, run_id: str) -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "smoke-test.txt"
        path.write_text("autofix synthetic artifact", encoding="utf-8")
        client.log_artifact(run_id, str(path), artifact_path="smoke")
        assert any(
            item.path == "smoke/smoke-test.txt" for item in client.list_artifacts(run_id, "smoke")
        )
        target = Path(directory) / "download"
        target.mkdir()
        downloaded = client.download_artifacts(run_id, "smoke/smoke-test.txt", str(target))
        assert Path(downloaded).read_text(encoding="utf-8") == "autofix synthetic artifact"


def main() -> int:  # noqa: PLR0915 - One CLI reports all independently verified capabilities.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-trace", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--artifact-run-id",
        help="Verify artifacts on an existing smoke run without repeating traces",
    )
    args = parser.parse_args()
    if args.verify_trace:
        return verify_trace()

    settings = config.mlflow
    if not settings.enabled:
        print("BLOCKED: MLflow disabled; no remote checks performed")
        return 1
    missing = settings.missing_credentials()
    if missing:
        print("BLOCKED: Missing " + ", ".join(missing))
        print("Configure project-root .env (process variables take precedence)")
        return 1
    print("Testing Databricks MLflow using shared application settings", flush=True)
    print(f"Host: {settings.databricks_host}", flush=True)
    print(f"Experiment ID: {settings.experiment_id}", flush=True)
    tracker = MLflowTracker()
    if not tracker.initialize():
        print(f"BLOCKED: Experiment authentication/read failed: {tracker.last_error}")
        return 1

    client = tracker.client
    results = {}
    run_id = args.artifact_run_id
    if not args.artifact_run_id:
        print("[1/3] Metrics and parameter round-trip", flush=True)
        try:
            run = client.create_run(
                settings.experiment_id, tags={"mlflow.runName": "autofix-connection-test"}
            )
            run_id = run.info.run_id
            print(f"run_id={run_id}", flush=True)
            client.log_param(run_id, "smoke_test", "true")
            client.log_metric(run_id, "test_success", 1)
            persisted = client.get_run(run_id)
            assert persisted.data.metrics.get("test_success") == 1
            assert persisted.data.params.get("smoke_test") == "true"
            results["metrics"] = True
            print("PASS: Remote metric and parameter read back", flush=True)
        except Exception as error:
            results["metrics"] = False
            print("FAIL: " + settings.safe_error(error), flush=True)

        print("[2/3] Persisted trace with agent/tool spans (60-second deadline)", flush=True)
        try:
            child = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--verify-trace"],
                check=False,
                timeout=60,
            )
            results["traces"] = child.returncode == 0
        except subprocess.TimeoutExpired:
            results["traces"] = False
            print("FAIL: Trace verification exceeded 60 seconds; child terminated", flush=True)
    else:
        print("Metrics/traces SKIPPED: resuming artifact check for existing run", flush=True)

    print("[3/3] Artifact upload/list/download/content round-trip", flush=True)
    try:
        assert run_id, "No remote run available for artifact upload"
        verify_artifact(client, run_id)
        results["artifacts"] = True
        print("PASS: Artifact content read back", flush=True)
    except Exception as error:
        results["artifacts"] = False
        print("FAIL: " + settings.safe_error(error), flush=True)

    if run_id and not args.artifact_run_id:
        try:
            client.set_terminated(run_id, status="FINISHED" if all(results.values()) else "FAILED")
        except Exception as error:
            results["run_finalization"] = False
            print("FAIL: " + settings.safe_error(error), flush=True)
    print(
        "Results: " + ", ".join(f"{key}={'PASS' if ok else 'FAIL'}" for key, ok in results.items()),
        flush=True,
    )
    return 0 if results and all(results.values()) else 1


if __name__ == "__main__":
    # MLflow prints Unicode run links; Windows redirected streams may use cp1252.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
