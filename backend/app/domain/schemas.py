"""Domain schemas and type definitions."""

from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class JobMode(StrEnum):
    LIVE = "live"
    BENCHMARK = "benchmark"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobOutcome(StrEnum):
    TESTS_PASSED = "tests_passed"
    UNVERIFIED = "unverified"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"
    BENCHMARK_RESOLVED = "benchmark_resolved"
    BENCHMARK_UNRESOLVED = "benchmark_unresolved"
    INFRASTRUCTURE_ERROR = "infrastructure_error"


class EventType(StrEnum):
    QUEUED = "queued"
    STARTED = "started"
    PHASE_CHANGED = "phase_changed"
    TOOL_STARTED = "tool_started"
    TOOL_FINISHED = "tool_finished"
    BASELINE_RESULT = "baseline_result"
    PATCH_PROPOSED = "patch_proposed"
    PATCH_APPLIED = "patch_applied"
    TEST_RESULT = "test_result"
    RETRY = "retry"
    EVALUATION_RESULT = "evaluation_result"
    TELEMETRY_STATUS = "telemetry_status"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentPhase(StrEnum):
    PREPARE = "prepare"
    PLAN = "plan"
    INVESTIGATE = "investigate"
    REPRODUCE = "reproduce"
    GENERATE_PATCH = "generate_patch"
    APPLY_VALIDATE = "apply_validate"
    EXECUTE_TESTS = "execute_tests"
    DECIDE = "decide"
    FINALIZE = "finalize"


class Variant(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"


class ToolResult(BaseModel):
    """Standardized tool execution result."""

    ok: bool
    data: Any = None
    error_code: str | None = None
    duration_ms: int = 0
    truncated: bool = False


class ToolCall(BaseModel):
    """Record of a tool invocation."""

    name: str
    args: dict[str, Any]
    result: ToolResult
    attempt: int
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class TestResult(BaseModel):
    """Structured test execution result."""

    __test__: ClassVar[bool] = False

    exit_code: int
    duration_ms: int
    targets: list[str]
    passed: int
    failed: int
    errors: int
    skipped: int
    failure_snippets: list[str] = Field(default_factory=list)
    meaningful_pass: bool = False


class PatchAttempt(BaseModel):
    """A single patch attempt record."""

    number: int
    diff_hash: str
    patch_path: str | None = None
    development_test: TestResult | None = None
    latency_ms: int = 0
    tokens: dict[str, int] = Field(default_factory=dict)
    status: str = "pending"


class JobCreate(BaseModel):
    """Request to create a repair job."""

    mode: JobMode
    repo_url: str | None = None
    ref: str | None = None
    issue_text: str | None = None
    issue_url: str | None = None
    expected_behavior: str | None = None
    test_profile_id: str = "pytest"
    variant: Variant = Variant.D

    @model_validator(mode="after")
    def validate_live_request(self) -> "JobCreate":
        if self.mode == JobMode.LIVE:
            if not self.repo_url or not (self.issue_text or self.issue_url):
                raise ValueError("repo_url and issue_text or issue_url required for live mode")
            # Deferred SDK, platform or service import avoids eager cycles.
            from app.repository.manager import RepositoryManager  # noqa: PLC0415

            if not RepositoryManager._is_valid_github_url(self.repo_url):
                raise ValueError("Public HTTPS GitHub repository URL required")
        return self


class JobSummary(BaseModel):
    """Job list item."""

    config: dict[str, Any] = Field(default_factory=dict)

    id: UUID
    mode: JobMode
    repo: str | None
    base_sha: str | None
    status: JobStatus
    outcome: JobOutcome | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobDetail(BaseModel):
    """Full job details for API response."""

    id: UUID
    mode: JobMode
    repo: str | None
    base_sha: str | None
    issue: str | None
    expected_behavior: str | None
    config: dict[str, Any]
    status: JobStatus
    outcome: JobOutcome | None
    progress: dict[str, Any] = Field(default_factory=dict)
    attempts: list[PatchAttempt] = Field(default_factory=list)
    result: dict[str, Any] | None = None
    error_code: str | None = None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested: bool = False
    mlflow_run_id: str | None = None
    observability: dict[str, Any] = Field(default_factory=dict)


class SSEEvent(BaseModel):
    """Server-Sent Event."""

    id: int
    event: EventType
    data: dict[str, Any]


class BenchmarkTaskSummary(BaseModel):
    """Curated benchmark task for selection."""

    task_id: str
    repo_url: str
    buggy_sha: str
    issue_text: str
    issue_source: str
    profile_id: str
    ready: bool


class CampaignCreate(BaseModel):
    """Start a benchmark campaign."""

    task_ids: list[str] = Field(min_length=1, max_length=25)
    variants: list[Variant] = Field(
        default_factory=lambda: [Variant.A, Variant.B, Variant.C, Variant.D],
        min_length=1,
        max_length=4,
    )

    @model_validator(mode="after")
    def unique_selections(self) -> "CampaignCreate":
        if len(set(self.task_ids)) != len(self.task_ids) or len(set(self.variants)) != len(
            self.variants
        ):
            raise ValueError("Tasks and variants must be unique")
        return self


class CampaignSummary(BaseModel):
    """Campaign list item."""

    id: UUID
    task_count: int
    variants: list[Variant]
    status: JobStatus
    created_at: datetime


class HealthResponse(BaseModel):
    """System health check."""

    python: bool
    git: bool
    docker: bool
    gemini: bool
    mlflow: bool
    sandbox_image: bool
    config: dict[str, Any]
    details: dict[str, dict[str, Any]] = Field(default_factory=dict)


# Type aliases for internal use
JobID = UUID
EventSeq = int
