"""Unit tests for domain schemas."""

from datetime import datetime
from uuid import uuid4

import pytest

from app.domain.schemas import (
    JobCreate,
    JobMode,
    JobOutcome,
    JobStatus,
    JobSummary,
    PatchAttempt,
    TestResult,
    ToolResult,
    Variant,
)


def test_job_mode_enum():
    assert JobMode.LIVE == "live"
    assert JobMode.BENCHMARK == "benchmark"


def test_job_status_enum():
    assert JobStatus.QUEUED == "queued"
    assert JobStatus.RUNNING == "running"
    assert JobStatus.FINISHED == "finished"
    assert JobStatus.FAILED == "failed"
    assert JobStatus.CANCELLED == "cancelled"


def test_job_outcome_enum():
    assert JobOutcome.TESTS_PASSED == "tests_passed"
    assert JobOutcome.UNVERIFIED == "unverified"
    assert JobOutcome.UNRESOLVED == "unresolved"
    assert JobOutcome.BENCHMARK_RESOLVED == "benchmark_resolved"


def test_tool_result():
    result = ToolResult(ok=True, data={"key": "value"}, duration_ms=100)
    assert result.ok is True
    assert result.data == {"key": "value"}
    assert result.duration_ms == 100


def test_test_result():
    result = TestResult(
        exit_code=0,
        duration_ms=5000,
        targets=["test_example.py"],
        passed=5,
        failed=0,
        errors=0,
        skipped=1,
        meaningful_pass=True,
    )
    assert result.meaningful_pass is True
    assert result.passed == 5


def test_patch_attempt():
    attempt = PatchAttempt(
        number=1,
        diff_hash="abc123",
        patch_path="/path/to/patch.diff",
        latency_ms=10000,
        tokens={"input_tokens": 100, "output_tokens": 50},
        status="tests_passed",
    )
    assert attempt.number == 1
    assert attempt.diff_hash == "abc123"


def test_job_create_validation():
    # Live mode requires repo_url and issue
    with pytest.raises(ValueError):
        JobCreate(mode=JobMode.LIVE, test_profile_id="pytest")

    # Valid live job
    job = JobCreate(
        mode=JobMode.LIVE,
        repo_url="https://github.com/owner/repo",
        issue_text="Bug description",
        test_profile_id="pytest",
    )
    assert job.mode == JobMode.LIVE
    assert job.repo_url == "https://github.com/owner/repo"


def test_job_summary():
    summary = JobSummary(
        id=uuid4(),
        mode=JobMode.LIVE,
        repo="https://github.com/owner/repo",
        base_sha="abc123",
        status=JobStatus.FINISHED,
        outcome=JobOutcome.TESTS_PASSED,
        created_at=datetime.utcnow(),
        started_at=datetime.utcnow(),
        finished_at=datetime.utcnow(),
    )
    assert summary.mode == JobMode.LIVE
    assert summary.outcome == JobOutcome.TESTS_PASSED


def test_variant_enum():
    assert Variant.A == "A"
    assert Variant.B == "B"
    assert Variant.C == "C"
    assert Variant.D == "D"
