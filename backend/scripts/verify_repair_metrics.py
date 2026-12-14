"""Read back an existing run; optionally add missing measured metrics without replay."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--job-id", required=True, type=UUID)
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--backfill", action="store_true")
    args = parser.parse_args()
    if args.settings:
        load_dotenv(args.settings, override=True, encoding="utf-8-sig")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from mlflow.entities import Metric  # noqa: PLC0415

    from app.config import config  # noqa: PLC0415
    from app.observability.metrics import repair_metrics  # noqa: PLC0415
    from app.observability.mlflow_client import MLflowTracker  # noqa: PLC0415

    folder = config.artifact_dir / str(args.job_id)
    result: dict[str, object] = {
        "job_id": str(args.job_id),
        "passed": False,
        "new_runs": 0,
        "gemini_calls": 0,
    }
    try:
        report = json.loads((folder / "test-report.json").read_text(encoding="utf-8"))
        status = json.loads((folder / "telemetry-status.json").read_text())
        if report.get("job_id") != str(args.job_id) or not status.get("run_id"):
            raise RuntimeError("No matching recorded report and remote run ID")
        tracker = MLflowTracker()
        if not tracker.initialize():
            raise RuntimeError(tracker.last_error or "MLflow unavailable")
        client = tracker.client
        assert client is not None
        run_id = status["run_id"]
        run = client.get_run(run_id)
        expected = repair_metrics(report)
        mismatched = {
            k: {"recorded": v, "remote": run.data.metrics[k]}
            for k, v in expected.items()
            if k in run.data.metrics and run.data.metrics[k] != v
        }
        if mismatched:
            raise RuntimeError("Recorded/remote metric mismatch: " + json.dumps(mismatched))
        missing = {k: v for k, v in expected.items() if k not in run.data.metrics}
        result["missing_before"] = missing
        if args.backfill and missing:
            client.log_batch(
                run_id,
                metrics=[Metric(k, v, int(time.time() * 1000), 0) for k, v in missing.items()],
                synchronous=True,
            )
            run = client.get_run(run_id)
        verified = all(run.data.metrics.get(k) == v for k, v in expected.items())
        result.update(
            run_id=run_id,
            experiment_id=run.info.experiment_id,
            run_status=run.info.status,
            recorded_metrics=expected,
            remote_metrics=run.data.metrics,
            passed=verified,
            backfilled=list(missing) if args.backfill else [],
        )
    except Exception as error:
        result["error"] = config.mlflow.safe_error(error)
    if folder.is_dir():
        (folder / "metrics-verification.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
