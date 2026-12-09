"""Benchmark metrics and reporting."""

from dataclasses import dataclass
from typing import Any


@dataclass
class BenchmarkMetrics:
    """Aggregated benchmark metrics."""

    total_tasks: int = 0
    resolved: int = 0
    unresolved: int = 0
    infrastructure_errors: int = 0
    patch_apply_rate: float = 0.0
    regression_failure_rate: float | None = None
    mean_latency_ms: float | None = None
    mean_tool_calls: float | None = None
    mean_tokens: float | None = None


def compute_metrics(results: list[dict[str, Any]]) -> BenchmarkMetrics:
    """Compute aggregate metrics from task results."""
    if not results:
        return BenchmarkMetrics()

    total = len(results)
    resolved = sum(1 for r in results if r.get("outcome") in ("resolved", "benchmark_resolved"))
    unresolved = sum(
        1 for r in results if r.get("outcome") in ("unresolved", "benchmark_unresolved")
    )
    infra_errors = sum(1 for r in results if r.get("outcome") == "infrastructure_error")

    patch_applied = sum(1 for r in results if r.get("patch_applied", False))
    regression_failed = sum(1 for r in results if r.get("regression_failed", False))

    latencies = [r.get("latency_ms", 0) for r in results if r.get("latency_ms") is not None]
    tool_calls = [r.get("tool_calls", 0) for r in results if r.get("tool_calls") is not None]
    tokens = [r.get("total_tokens", 0) for r in results if r.get("total_tokens") is not None]

    return BenchmarkMetrics(
        total_tasks=total,
        resolved=resolved,
        unresolved=unresolved,
        infrastructure_errors=infra_errors,
        patch_apply_rate=patch_applied / total if total > 0 else 0.0,
        regression_failure_rate=regression_failed
        / sum(r.get("regression_failed") is not None for r in results)
        if any(r.get("regression_failed") is not None for r in results)
        else None,
        mean_latency_ms=sum(latencies) / len(latencies) if latencies else None,
        mean_tool_calls=sum(tool_calls) / len(tool_calls) if tool_calls else None,
        mean_tokens=sum(tokens) / len(tokens) if tokens else None,
    )
