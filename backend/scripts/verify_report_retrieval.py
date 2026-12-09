"""Check saved Gemini patch with deployment sandbox; no LLM or repair-job submission."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from uuid import UUID, uuid4

from dotenv import load_dotenv
from pydantic import ValidationError


def main() -> int:  # noqa: PLR0915 -- bounded verification stages and evidence in one CLI
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--job-id", type=UUID, required=True)
    args = parser.parse_args()
    if not args.settings.is_file():
        parser.error("Deployment settings file does not exist")
    load_dotenv(args.settings, override=True, encoding="utf-8-sig")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from app.config import config  # noqa: PLC0415
    except ValidationError as error:
        print("Existing deployment settings rejected; no authentication or CORS settings changed.")
        print(json.dumps([item["msg"] for item in error.errors(include_input=False)]))
        return 1
    from app.db.connection import transaction, worker_lease  # noqa: PLC0415
    from app.db.repository import get_job  # noqa: PLC0415
    from app.repository.manager import RepositoryManager  # noqa: PLC0415
    from app.sandbox.runner import SandboxRunner  # noqa: PLC0415

    if not config.deployment_mode or not config.demo_mode:
        parser.error("Existing protected deployment configuration is required")
    config.validate_deployment()
    verification = uuid4()
    output = config.artifact_dir / ("report-retrieval-check-" + str(verification))
    result: dict[str, object] = {
        "source_job": str(args.job_id),
        "verification_id": str(verification),
        "new_repair_jobs": 0,
        "gemini_calls": 0,
        "passed": False,
    }
    runner = None
    try:
        # Refuse a second coordinator. Stop the backend cleanly before checking.
        result["stage"] = "coordinator_lease"
        print("Verification stage: coordinator_lease", flush=True)
        with worker_lease():
            with transaction() as conn:
                active = conn.execute(
                    "SELECT count(*) FROM jobs WHERE status IN ('queued','running')"
                ).fetchone()[0]
            if active:
                raise RuntimeError("Finish/cancel active work before verification")
            job = get_job(args.job_id)
            if (
                job is None
                or job.repo != "builtin:off-by-one"
                or job.config.get("fixture_id") != "off-by-one"
            ):
                raise RuntimeError("Saved patch must belong to the trusted off-by-one fixture")
            patch_file = config.artifact_dir / str(args.job_id) / "attempt-1.diff"
            patch = patch_file.read_text(encoding="utf-8")
            result["saved_gemini_patch_sha256"] = hashlib.sha256(
                patch_file.read_bytes()
            ).hexdigest()
            fixture = Path(__file__).resolve().parents[1] / "tests/fixtures/buggy_python"

            def hashes() -> dict[str, str]:
                return {
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in fixture.glob("*.py")
                }

            before = hashes()
            started = time.monotonic()
            result["stage"] = "prepare_fixture"
            print("Verification stage: prepare_fixture", flush=True)
            workspace = RepositoryManager(verification).prepare_fixture("off-by-one")
            result["stage"] = "connect_docker"
            print("Verification stage: connect_docker", flush=True)
            runner = SandboxRunner(verification, workspace)
            runner.job_deadline = started + config.agent.job_timeout
            result["stage"] = "initialize_sandbox"
            print("Verification stage: initialize_sandbox", flush=True)
            runner.start()
            result["stage"] = "baseline_tests"
            print("Verification stage: baseline_tests", flush=True)
            baseline = runner.run_tests()
            result["baseline"] = baseline.model_dump()
            if baseline.errors or not baseline.failed:
                raise RuntimeError("Baseline did not reproduce the fixture failure")
            result["stage"] = "apply_saved_patch"
            print("Verification stage: apply_saved_patch", flush=True)
            applied = runner.apply_patch(patch)
            result["saved_patch_application"] = applied.model_dump()
            if not applied.ok:
                raise RuntimeError("Saved AI patch rejected; no manual edits permitted")
            result["stage"] = "patched_tests"
            print("Verification stage: patched_tests", flush=True)
            repaired = runner.run_tests()
            result["patched_tests"] = repaired.model_dump()
            if not repaired.meaningful_pass:
                raise RuntimeError("No verified passing tests after applying saved patch")
            result["stage"] = "final_regression"
            print("Verification stage: final_regression", flush=True)
            final = runner.run_tests()
            result["final_regression"] = final.model_dump()
            runner.assert_tests_unchanged()
            result["original_fixture_unchanged"] = before == hashes()
            result["report_retrieval_timeout"] = config.sandbox.report_retrieval_timeout
            result["report_retrieval_max_attempts"] = config.sandbox.report_retrieval_max_attempts
            result["passed"] = final.meaningful_pass and before == hashes()
    except Exception as error:
        result["error"] = config.mlflow.safe_error(error)
    finally:
        if runner is not None:
            try:
                runner.stop()
            except Exception as error:
                result["cleanup_error"] = config.mlflow.safe_error(error)
                result["passed"] = False
        output.mkdir(parents=True, exist_ok=True)
        (output / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print("Evidence: " + str(output / "verification.json"))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
