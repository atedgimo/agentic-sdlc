"""Task model: what the orchestrator knows about one unit of work.

A Task is created from a TaskSpec, moves through TaskState, and accumulates
Attempts (one per agent invocation). Step 4 allows a single attempt; the
retry/escalation loop of step 5 only adds attempts, not new shapes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid4().hex[:12]


class TaskState(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"


class TaskSpec(BaseModel):
    """What the caller asks for."""

    goal: str = Field(min_length=1, description="What must be achieved, in plain language")
    project: str = Field(default="sample-project", description="Workspace directory the agent works in")
    agent: str = Field(default="coder", description="Agent name from the declared pipeline graph")


class Attempt(BaseModel):
    """One invocation of one agent for a task."""

    n: int
    agent: str
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    state: TaskState = TaskState.running
    a2a_task_id: str | None = None
    a2a_state: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)  # llm_turns, tool_calls, tools, usage, seconds
    report: str | None = None
    error: str | None = None
    trace_id: str | None = None
    trace_url: str | None = None


class Task(BaseModel):
    id: str = Field(default_factory=new_id)
    spec: TaskSpec
    state: TaskState = TaskState.queued
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    max_attempts: int = 1
    attempts: list[Attempt] = Field(default_factory=list)

    @property
    def last_attempt(self) -> Attempt | None:
        return self.attempts[-1] if self.attempts else None

    def touch(self) -> None:
        self.updated_at = utcnow()
