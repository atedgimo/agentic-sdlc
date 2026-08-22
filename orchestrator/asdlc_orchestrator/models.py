"""Task model: what the orchestrator knows about one unit of work.

A Task is created from a TaskSpec, moves through TaskState, and accumulates
Attempts — one per agent invocation (step). The Coder↔Testing loop (step 5)
adds gates, loops and escalation; the shapes stay flat and JSON-friendly
because the repository stores the whole Task as one document.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid4().hex[:12]


class TaskState(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"        # infrastructure / protocol failure (agent unreachable, bad response, cap hit)
    escalated = "escalated"  # the agents exhausted their loops — a human must look (HITL in step 8)


class TaskSpec(BaseModel):
    """What the caller asks for."""

    goal: str = Field(min_length=1, description="What must be achieved, in plain language")
    project: str = Field(default="sample-project", description="Workspace directory the agents work in")
    agent: str | None = Field(
        default=None,
        description="Run a single step with this agent only (ad-hoc, no gate). Omit to run the declared pipeline.",
    )
    max_loops: int | None = Field(default=None, ge=0, le=10, description="Override the pipeline's max_loops")


class GateResult(BaseModel):
    """Deterministic verdict of a quality gate, computed from tool evidence — never from agent prose."""

    name: str
    passed: bool
    reasons: list[str] = Field(default_factory=list)
    feedback: str | None = None  # what the next attempt is told


class Attempt(BaseModel):
    """One invocation of one agent for one pipeline step."""

    n: int
    step: str
    agent: str

    @model_validator(mode="before")
    @classmethod
    def _legacy_step(cls, data: Any) -> Any:
        """Documents written before step 5 have no `step`: derive it from the agent name."""
        if isinstance(data, dict) and "step" not in data and "agent" in data:
            data = {**data, "step": data["agent"]}
        return data
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    state: TaskState = TaskState.running
    input_context: str | None = None  # feedback handed in from a failed gate (loop)
    retries: int = 0                  # transport retries (rate limits), not agent attempts
    a2a_task_id: str | None = None
    a2a_state: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)  # llm_turns, tool_calls, tools, usage, seconds
    report: str | None = None
    verdict: dict[str, Any] | None = None  # parsed JSON verdict (testing)
    gate: GateResult | None = None
    error: str | None = None
    trace_id: str | None = None
    trace_url: str | None = None


class Task(BaseModel):
    id: str = Field(default_factory=new_id)
    spec: TaskSpec
    state: TaskState = TaskState.queued
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    loops: int = 0          # how many times a failed gate sent the work back
    max_loops: int = 3      # from the pipeline step (or TaskSpec.max_loops)
    attempts: list[Attempt] = Field(default_factory=list)
    escalation: dict[str, Any] | None = None  # {reason, feedback, step, attempts}

    @property
    def last_attempt(self) -> Attempt | None:
        return self.attempts[-1] if self.attempts else None

    def touch(self) -> None:
        self.updated_at = utcnow()
