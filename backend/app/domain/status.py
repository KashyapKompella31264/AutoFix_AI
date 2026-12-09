"""Status constants and helpers."""

from app.domain.schemas import JobOutcome, JobStatus

# Status transitions
VALID_TRANSITIONS = {
    JobStatus.QUEUED: [JobStatus.RUNNING, JobStatus.CANCELLED],
    JobStatus.RUNNING: [JobStatus.FINISHED, JobStatus.FAILED, JobStatus.CANCELLED],
    JobStatus.FINISHED: [],
    JobStatus.FAILED: [],
    JobStatus.CANCELLED: [],
}


def can_transition(from_status: JobStatus, to_status: JobStatus) -> bool:
    """Check if a status transition is valid."""
    return to_status in VALID_TRANSITIONS.get(from_status, [])


# Outcome descriptions
OUTCOME_DESCRIPTIONS = {
    JobOutcome.TESTS_PASSED: "All development tests passed",
    JobOutcome.UNVERIFIED: "Tests could not be run (infrastructure issue)",
    JobOutcome.PARTIAL: "Some tests passed, but not all",
    JobOutcome.UNRESOLVED: "Bug not fixed within attempt budget",
    JobOutcome.BENCHMARK_RESOLVED: "Independent evaluation passed",
    JobOutcome.BENCHMARK_UNRESOLVED: "Independent evaluation failed",
    JobOutcome.INFRASTRUCTURE_ERROR: "System error prevented completion",
}


def get_outcome_description(outcome: JobOutcome) -> str:
    """Get human-readable description of outcome."""
    return OUTCOME_DESCRIPTIONS.get(outcome, "Unknown outcome")
