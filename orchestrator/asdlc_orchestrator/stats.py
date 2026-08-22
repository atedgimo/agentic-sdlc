"""Fleet numbers, computed from the task store (not client math over the snapshot)."""

from __future__ import annotations

import statistics
from datetime import datetime, timezone
from typing import Any

from .models import Task, TaskState


def compute(tasks: list[Task], now: datetime | None = None, since: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    day_start = since or now.replace(hour=0, minute=0, second=0, microsecond=0)
    in_flight = sum(1 for t in tasks if t.state in (TaskState.queued, TaskState.running))
    awaiting = sum(1 for t in tasks if t.state is TaskState.awaiting_approval)
    tool_asks = sum(1 for t in tasks if t.state is TaskState.awaiting_approval and t.pending is not None and t.pending.kind == "tool")
    escalated = sum(1 for t in tasks if t.state is TaskState.escalated)
    done_today = sum(1 for t in tasks if t.state is TaskState.completed and t.updated_at >= day_start)
    gated = sorted((a for t in tasks for a in t.attempts if a.gate is not None), key=lambda a: a.started_at, reverse=True)[:40]
    rate = (sum(1 for a in gated if a.gate and a.gate.passed) / len(gated)) if gated else None
    durations = [(t.updated_at - t.created_at).total_seconds() for t in tasks
                 if t.state is TaskState.completed and t.cursor.pipeline == "feature"]
    return {
        "in_flight": in_flight,
        "awaiting_you": awaiting,
        "tool_asks": tool_asks,
        "escalated": escalated,
        "done_today": done_today,
        "gate_pass_rate": None if rate is None else round(rate, 3),
        "gated_attempts": len(gated),
        "typical_duration_s": None if not durations else round(statistics.median(durations)),
        "strips": len(tasks),
        "since": day_start.isoformat(),
    }
