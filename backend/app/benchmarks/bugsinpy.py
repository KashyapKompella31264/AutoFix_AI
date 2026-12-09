"""Pinned BugsInPy task metadata and independent Docker evaluation."""

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import docker

from app.benchmarks.base import AgentTask, Evaluation, TaskSummary, Workspace
from app.config import PROJECT_ROOT, config
from app.repository.manager import RepositoryManager, git_environment
from app.sandbox.runner import SandboxCommandTimeoutError, SandboxRunner
from app.sandbox.validation import validate_pytest_targets

CALIBRATION_SCHEMA_VERSION = 2
CALIBRATION_REVISIONS = ("buggy", "fixed")


class BugsInPyAdapter:
    def __init__(self, manifest_path: Path | None = None) -> None:
        self.manifest_path = manifest_path or PROJECT_ROOT / "benchmarks/manifests/dev.json"

    def manifest(self) -> dict[str, Any]:
        value = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Manifest must be an object")
        return {str(key): item for key, item in value.items()}

    def metadata(self, task_id: str) -> dict[str, Any]:
        for task in self.manifest().get("tasks", []):
            if task["task_id"] == task_id:
                return dict(task)
        raise ValueError(f"Unknown task: {task_id}")

    # Each return identifies a distinct failed readiness gate.
    def readiness_error(self, task: dict[str, Any]) -> str | None:  # noqa: PLR0911
        if not task.get("ready"):
            return "Task has not been calibrated"
        for value in (
            self.manifest().get("dataset_revision"),
            task.get("buggy_sha"),
            task.get("fixed_sha"),
        ):
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
                return "Dataset, buggy and fixed commits must be immutable SHA pins"
        if not task.get("independent_test_files"):
            return "Independent tests have not been configured"
        try:
            report = json.loads(self.calibration_path(task["task_id"]).read_text())
        except (OSError, ValueError):
            return "Missing calibration report"
        if (
            report.get("schema_version") != CALIBRATION_SCHEMA_VERSION
            or report.get("status") != "passed"
        ):
            return "Calibration is incomplete, failed or uses an outdated test scope"
        expected = self.fingerprint(task)
        if (
            report.get("fingerprint") != expected
            or not report.get("buggy_failed")
            or not report.get("fixed_passed")
        ):
            return "Calibration does not match the current task configuration"
        try:
            if report.get("image_id") != self.current_image_id():
                return "Sandbox image changed since calibration"
        except docker.errors.DockerException:
            return "Calibrated sandbox image cannot be verified; check Docker health"
        return None

    def current_image_id(self) -> str:
        client = docker.from_env(timeout=5)
        try:
            return str(client.images.get(config.sandbox.image).id)
        finally:
            client.close()

    def calibration_path(self, task_id: str) -> Path:
        name = hashlib.sha256(task_id.encode()).hexdigest()
        return PROJECT_ROOT / "benchmarks/calibration" / (name + ".json")

    def fingerprint(self, task: dict[str, Any]) -> str:
        values = {key: value for key, value in task.items() if key != "ready"}
        values["dataset_revision"] = self.manifest().get("dataset_revision")
        values["sandbox_image"] = config.sandbox.image
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()

    def test_targets(self, task: dict[str, Any], development: bool = False) -> tuple[str, ...]:
        key = "development_test_targets" if development else "test_targets"
        targets = task.get(key)
        if targets is None:
            targets = [
                name for name in task.get("independent_test_files", []) if name.endswith(".py")
            ]
        if not isinstance(targets, list):
            raise ValueError(f"{key} must be a list of vetted pytest selectors")
        return validate_pytest_targets(targets)

    def list_tasks(self) -> list[TaskSummary]:
        return [
            TaskSummary(
                task_id=t["task_id"],
                repo_url=t["repo_url"],
                buggy_sha=t["buggy_sha"],
                issue_text=t["issue_text"],
                issue_source=t["issue_source"],
                profile_id=t["profile_id"],
                ready=self.readiness_error(t) is None,
            )
            for t in self.manifest().get("tasks", [])
        ]

    def load_agent_task(self, task_id: str) -> AgentTask:
        task = self.metadata(task_id)
        error = self.readiness_error(task)
        if error:
            raise ValueError(error)
        return AgentTask(**{key: task[key] for key in AgentTask.__dataclass_fields__})

    def prepare_agent_workspace(self, task_id: str) -> Workspace:
        task = self.load_agent_task(task_id)
        manager = RepositoryManager(uuid4())
        path = manager.prepare_workspace(task.repo_url, task.buggy_sha)
        self.provision_development_tests(task_id, path)
        return Workspace(path=str(path), base_sha=task.buggy_sha)

    def _independent_workspace(
        self, task: dict[str, Any], ref: str
    ) -> tuple[RepositoryManager, Path, dict[str, str]]:
        manager = RepositoryManager(uuid4())
        source = manager.prepare_workspace(task["repo_url"], ref)
        try:
            return manager, source, self._copy_pinned_tests(task, source)
        except Exception:
            manager.cleanup()
            raise

    def _copy_pinned_tests(self, task: dict[str, Any], source: Path) -> dict[str, str]:
        """Copy vetted upstream test bytes only; fixed implementation stays outside agent source."""
        fixed = RepositoryManager(uuid4())
        try:
            test_source = fixed.prepare_workspace(task["repo_url"], task["fixed_sha"])
            hashes = {}
            for relative in task["independent_test_files"]:
                path = Path(relative)
                if path.is_absolute() or ".." in path.parts or ":" in relative or "\\" in relative:
                    raise ValueError("Unsafe independent test path")
                origin = test_source / path
                if (
                    not origin.resolve().is_relative_to(test_source.resolve())
                    or origin.is_symlink()
                    or not origin.is_file()
                    or not SandboxRunner._is_test(path)
                ):
                    raise ValueError("Independent overlays must be regular test files")
                target = source / path
                if target.is_symlink() or not target.resolve().is_relative_to(source.resolve()):
                    raise ValueError("Unsafe independent test target")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, target)
                hashes[path.as_posix()] = hashlib.sha256(target.read_bytes()).hexdigest()
            return hashes
        finally:
            fixed.cleanup()

    def provision_development_tests(self, task_id: str, source: Path) -> dict[str, str]:
        """Freeze the calibrated public regression tests into the agent's disposable baseline."""
        task = self.metadata(task_id)
        hashes = self._copy_pinned_tests(task, source)
        report = json.loads(self.calibration_path(task_id).read_text())
        if hashes != report.get("independent_test_hashes"):
            raise ValueError("Development test content differs from successful calibration")
        # Pin these unchanged upstream tests before the sandbox freezes them. Retry
        # restoration must regard this provisioned test set as the original baseline.
        prefix = ["git", "-c", "core.hooksPath=" + os.devnull]

        def git(args: list[str]) -> subprocess.CompletedProcess[bytes]:
            return subprocess.run(
                [*prefix, *args],
                cwd=source,
                env=git_environment(),
                capture_output=True,
                timeout=30,
                check=True,
            )

        git(["add", "--", *hashes])
        staged = git(["diff", "--cached", "--name-only"]).stdout.decode().splitlines()
        if set(staged) - hashes.keys():
            raise ValueError("Unexpected source changes while freezing benchmark tests")
        if staged:
            git(["commit", "-m", "Freeze calibrated development tests"])
        return hashes

    def _calibration_snapshot(
        self,
        task: dict[str, Any],
        ref: str,
        targets: tuple[str, ...],
        update: Callable[[dict[str, Any]], None],
    ) -> dict[str, Any]:
        run: dict[str, Any] = {"ref": ref, "status": "running", "stage": "prepare_workspace"}
        manager = None
        runner = None
        update(run)
        try:
            manager, source, hashes = self._independent_workspace(task, ref)
            run["independent_test_hashes"] = hashes
            run["stage"] = "initialize_sandbox"
            update(run)
            runner = SandboxRunner(uuid4(), source, test_targets=targets)
            runner.start()
            run["image_id"] = str(runner.client.images.get(config.sandbox.image).id)
            run["stage"] = "check_environment"
            update(run)
            code, version = runner._exec(["python", "--version"], timeout=5)
            if code:
                raise RuntimeError("Cannot verify benchmark Python environment: " + version)
            run["python_version"] = version.strip()
            run["stage"] = "execute_selected_tests"
            update(run)
            run["result"] = runner.run_tests().model_dump()
            run["status"] = "completed"
        except Exception as error:
            run["status"] = "timed_out" if isinstance(error, TimeoutError) else "error"
            run["error"] = config.mlflow.safe_error(error)
            run["error_type"] = type(error).__name__
            if isinstance(error, SandboxCommandTimeoutError):
                run.update(
                    command=error.command,
                    timeout_seconds=error.timeout_seconds,
                    output_tail=error.output_tail,
                )
        finally:
            for resource in (runner, manager):
                if resource is None:
                    continue
                try:
                    if isinstance(resource, SandboxRunner):
                        resource.stop()
                    else:
                        resource.cleanup()
                except Exception as error:
                    run["status"] = "error"
                    run.setdefault("cleanup_errors", []).append(config.mlflow.safe_error(error))
        update(run)
        return run

    def calibrate(
        self, task_id: str, progress: Callable[[str], None] | None = None
    ) -> dict[str, Any]:
        task = self.metadata(task_id)
        targets = self.test_targets(task)
        for name in ("buggy_sha", "fixed_sha"):
            if not re.fullmatch(r"[0-9a-f]{40}", task[name]):
                raise ValueError("Calibration requires actual immutable commits")
        report: dict[str, Any] = {
            "schema_version": CALIBRATION_SCHEMA_VERSION,
            "task_id": task_id,
            "status": "running",
            "fingerprint": self.fingerprint(task),
            "test_targets": list(targets),
            "buggy_failed": False,
            "fixed_passed": False,
            "image_id": None,
            "runs": [],
            "reports": [],
            "errors": [],
        }
        path = self.calibration_path(task_id)
        path.parent.mkdir(parents=True, exist_ok=True)

        def save() -> None:
            report["updated_at"] = datetime.now(UTC).isoformat()
            path.write_text(json.dumps(report, indent=2), encoding="utf-8")

        save()
        for label in CALIBRATION_REVISIONS:

            def update(run: dict[str, Any], label: str = label) -> None:
                run["revision"] = label
                report["active_run"] = run
                save()
                if progress:
                    progress(f"{label}: {run['stage']} ({run['status']})")

            run = self._calibration_snapshot(task, task[label + "_sha"], targets, update)
            report["runs"].append(run)
            report["active_run"] = None
            if run["status"] != "completed":
                report["errors"].append(run.get("error", "Sandbox cleanup failed"))
                break
            report["reports"].append(run["result"])
            save()
        if len(report["runs"]) == len(CALIBRATION_REVISIONS) and not report["errors"]:
            buggy, fixed = report["runs"]
            first, second = buggy["result"], fixed["result"]
            report["buggy_failed"] = (
                first["exit_code"] == 1 and first["failed"] > 0 and first["errors"] == 0
            )
            report["fixed_passed"] = second["meaningful_pass"]
            if buggy["image_id"] == fixed["image_id"]:
                report["image_id"] = buggy["image_id"]
            if buggy["independent_test_hashes"] != fixed["independent_test_hashes"]:
                report["errors"].append("Independent test files differ between snapshots")
            report["independent_test_hashes"] = fixed["independent_test_hashes"]
        report["status"] = (
            "passed"
            if (
                report["buggy_failed"]
                and report["fixed_passed"]
                and report["image_id"]
                and not report["errors"]
            )
            else "failed"
        )
        if report["status"] == "failed" and not report["errors"]:
            report["errors"].append(
                "Selected tests did not demonstrate buggy-fail and fixed-pass in the same image"
            )
        save()
        if progress:
            progress("Calibration report: " + str(path))
        return report

    def evaluate_frozen_patch(self, task_id: str, patch: str) -> Evaluation:
        self.load_agent_task(task_id)
        task = self.metadata(task_id)
        manager, source, hashes = self._independent_workspace(task, task["buggy_sha"])
        runner = None
        try:
            runner = SandboxRunner(uuid4(), source, test_targets=self.test_targets(task))
            runner.start()
            applied = runner.apply_patch(patch)
            result = (
                runner.run_tests().model_dump()
                if applied.ok
                else {"error": applied.message, "meaningful_pass": False}
            )
            result["independent_test_hashes"] = hashes
            outcome = "benchmark_resolved" if result["meaningful_pass"] else "benchmark_unresolved"
            return Evaluation(
                evaluation_id=uuid4(),
                task_id=task_id,
                frozen_hash=hashlib.sha256(patch.encode()).hexdigest(),
                outcome=outcome,
                bug_tests=result,
                regression_tests=result,
            )
        finally:
            if runner:
                runner.stop()
            manager.cleanup()

    def reference_for_completed_evaluation(self, evaluation_id: UUID) -> str:
        # Deferred SDK, platform or service import avoids eager cycles.
        from app.db.repository import get_evaluation  # noqa: PLC0415

        evaluation = get_evaluation(evaluation_id)
        if not evaluation:
            raise ValueError("Evaluation is not complete")
        return "Reference commit: " + str(self.metadata(evaluation["task_id"])["fixed_sha"])


def get_bugsinpy_adapter() -> BugsInPyAdapter:
    return BugsInPyAdapter()
