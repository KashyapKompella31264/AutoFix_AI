"""Benchmark base classes and protocols."""

from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID


@dataclass
class TaskSummary:
    task_id: str
    repo_url: str
    buggy_sha: str
    issue_text: str
    issue_source: str
    profile_id: str
    ready: bool


@dataclass
class AgentTask:
    task_id: str
    repo_url: str
    buggy_sha: str
    issue_text: str
    issue_source: str
    profile_id: str


@dataclass
class Workspace:
    path: str
    base_sha: str


@dataclass
class Evaluation:
    evaluation_id: UUID
    task_id: str
    frozen_hash: str
    outcome: str
    bug_tests: dict[str, Any] | None
    regression_tests: dict[str, Any] | None


class BenchmarkAdapter(Protocol):
    """Protocol for benchmark adapters."""

    def list_tasks(self) -> list[TaskSummary]: ...

    def load_agent_task(self, task_id: str) -> AgentTask: ...

    def prepare_agent_workspace(self, task_id: str) -> Workspace: ...

    def evaluate_frozen_patch(self, task_id: str, patch: str) -> Evaluation: ...

    def reference_for_completed_evaluation(self, evaluation_id: UUID) -> str: ...
