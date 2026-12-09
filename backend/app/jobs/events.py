"""Event helpers for job progress."""

from __future__ import annotations

from typing import Any

from app.db.repository import add_event, get_latest_event_seq
from app.domain.schemas import EventType


def emit_job_event(job_id: str, event_type: EventType, payload: dict[str, Any]) -> int:
    """Emit an event for a job."""
    seq = get_latest_event_seq(job_id) + 1
    add_event(job_id, seq, event_type, payload)
    return seq
