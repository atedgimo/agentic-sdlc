"""Task model: what the orchestrator knows about one unit of work.

A Task is created from a TaskSpec (a plain goal, or a FeatureRequest that enters the
full pipeline), moves through TaskState, and accumulates Attempts — one per agent
invocation. Step 6 adds: feature requests, validated artifacts (spec / ADR / plan),
a persisted cursor so the engine can pause for human approval and resume, decisions,
and per-work-item execution. Everything stays flat and JSON-friendly: the repository
stores the whole Task as one document.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid4().hex[:12]


class TaskState(StrEnum):
    queued = "queued"
    running = "running"
    awaiting_approval = "awaiting_approval"  # HITL: a human must approve / request changes / cancel
    completed = "completed"
    failed = "failed"        # infrastructure / protocol failure (agent unreachable, bad response, cap hit)
    escalated = "escalated"  # the agents exhausted their loops — a human must retry (with feedback) or cancel
    cancelled = "cancelled"


class FeatureRequest(BaseModel):
    """What comes from outside: the PDM's input."""

    title: str = Field(min_length=3)
    description: str = Field(min_length=10, description="Markdown: problem, context, examples")
    constraints: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    acceptance_hints: list[str] = Field(default_factory=list)
    project: str = "sample-project"
    source: Literal["ui", "file", "api"] = "api"
    source_ref: str | None = None


class Artifacts(BaseModel):
    spec: dict[str, Any] | None = None
    adr: dict[str, Any] | None = None
    plan: dict[str, Any] | None = None

    def get(self, kind: str) -> dict[str, Any] | None:
        return getattr(self, kind, None)

    def set(self, kind: str, value: dict[str, Any] | None) -> None:
        setattr(self, kind, value)


class EvalSpec(BaseModel):
    """Step 10: run ONE declared pipeline step on given inputs — the evaluation harness. The step is cloned from the
    declared pipeline (same prompt, gate, artifact path), approvals are off, gated tools are auto-approved, loops are 0;
    the task record then carries the gate checks, artifact, verdict and evidence the evaluators need."""

    step: str = Field(description="a declared step: spec | design | plan | implement | verify")
    artifacts: Artifacts = Field(default_factory=Artifacts, description="upstream artifacts the step reads (spec / adr / plan)")
    work_item: int | None = Field(default=None, description="index into artifacts.plan.tasks for implement / verify")
    files_allowed: list[str] = Field(default_factory=list, description="scope for implement when no plan item is given")
    dataset: str | None = None
    item: str | None = None
    run: str | None = None


class TaskSpec(BaseModel):
    """What the caller asks for: a goal (code pipeline / ad-hoc) or a feature request (feature pipeline)."""

    goal: str | None = Field(default=None, description="Plain goal (code pipeline); derived from the request's title otherwise")
    project: str = Field(default="sample-project")
    request: FeatureRequest | None = None
    pipeline: str | None = Field(default=None, description="'feature' | 'code'; default: feature when a request is given, else code")
    agent: str | None = Field(default=None, description="Run a single step with this agent only (ad-hoc, no gate, no approval)")
    max_loops: int | None = Field(default=None, ge=0, le=10)
    auto_approve: bool = Field(default=False, description="Skip human approvals (demos, tests, CI)")
    unattended: bool = Field(default=False, description="Also answer gated tool calls automatically (evaluations, CI)")
    eval: EvalSpec | None = Field(default=None, description="Step 10: evaluate one step on given inputs (pipeline 'eval')")
    # Step 11: the git-backed workspace and the project memory
    git: Literal["remote", "local"] = Field(default="remote", description="remote: push accepted work to the target repository and open a draft PR on completion; local: commits stay in the task's clone (evaluations)")
    memory: bool = Field(default=True, description="inject the project's notes into the prompts and learn from this task (off for evaluations)")
    setup: dict[str, str] = Field(default_factory=dict, description="files (clone-relative path → content) written and committed on the fresh clone before the first step")

    @model_validator(mode="after")
    def _derive(self) -> "TaskSpec":
        if self.request is not None:
            self.project = self.request.project
            if not self.goal:
                self.goal = self.request.title
        if self.eval is not None:
            self.pipeline = "eval"
            self.auto_approve = True
            self.unattended = True
            self.git = "local"
            self.memory = False
            if not self.goal:
                self.goal = f"eval {self.eval.dataset or ''}/{self.eval.item or self.eval.step}".strip("/ ")
        if not self.goal or not self.goal.strip():
            raise ValueError("either goal or request is required")
        if self.pipeline is None:
            self.pipeline = "feature" if self.request is not None else "code"
        return self


class GateCheck(BaseModel):
    """One deterministic check inside a gate (the UI lists them: ✓ every task has files_allowed …)."""

    name: str
    passed: bool
    detail: str | None = None


class GateResult(BaseModel):
    """Deterministic verdict of a quality gate, computed from tool evidence — never from agent prose."""

    name: str
    passed: bool
    reasons: list[str] = Field(default_factory=list)
    feedback: str | None = None  # what the next attempt is told
    artifact: dict[str, Any] | None = None  # validated artifact (artifact gates)
    checks: list[GateCheck] = Field(default_factory=list)


class ToolRequest(BaseModel):
    """A gated tool call the agent wants to make (kagent paused the run for it)."""

    confirmation_id: str | None = None  # id of the adk_request_confirmation call
    call_id: str | None = None          # id of the original function call
    name: str
    args: dict[str, Any] = Field(default_factory=dict)
    hint: str | None = None


class ToolDecision(BaseModel):
    """Audit record of one answer to a gated tool call (a policy's or a human's)."""

    at: datetime = Field(default_factory=utcnow)
    tool: str
    args_digest: str
    decision: Literal["approve", "reject"]
    auto: bool = False
    reason: str | None = None  # the policy rule, or the reviewer's comment


class Attempt(BaseModel):
    """One invocation of one agent for one pipeline step (optionally for one work item)."""

    n: int
    step: str
    agent: str
    work_item: int | None = None
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    state: TaskState = TaskState.running
    input_context: str | None = None  # feedback handed in (failed gate, or a human's requested changes)
    retries: int = 0
    a2a_task_id: str | None = None
    a2a_state: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    report: str | None = None
    verdict: dict[str, Any] | None = None
    artifact: dict[str, Any] | None = None  # validated spec / adr / plan produced by this attempt
    gate: GateResult | None = None
    error: str | None = None
    trace_id: str | None = None
    trace_url: str | None = None
    approvals: list[ToolDecision] = Field(default_factory=list)  # gated tool calls answered during this attempt
    evidence: dict[str, Any] = Field(default_factory=dict)  # e.g. {"pytest": {"passed", "summary", "output_tail"}} for triage

    @model_validator(mode="before")
    @classmethod
    def _legacy_step(cls, data: Any) -> Any:
        if isinstance(data, dict) and "step" not in data and "agent" in data:
            data = {**data, "step": data["agent"]}
        return data


class Cursor(BaseModel):
    """Where the engine is; persisted so a pause (approval) or a restart can resume."""

    pipeline: str = "code"
    step_index: int = 0
    work_item: int | None = None


class Pending(BaseModel):
    """What the task waits for: a step hand-off (kind=step) or a gated tool call mid-attempt (kind=tool)."""

    kind: Literal["step", "tool"] = "step"
    step: str
    attempt_n: int
    artifact_kind: str | None = None
    since: datetime = Field(default_factory=utcnow)
    # kind=tool: the call, where to resume (the SAME A2A task), what the agent did so far
    tool: ToolRequest | None = None
    a2a_task_id: str | None = None
    context_id: str | None = None
    writes_so_far: list[str] = Field(default_factory=list)
    # set by decide(), consumed by the engine when it resumes the agent
    resolution: Literal["approve", "reject"] | None = None
    resolution_reason: str | None = None


class Decision(BaseModel):
    at: datetime = Field(default_factory=utcnow)
    step: str
    attempt_n: int | None = None
    decision: Literal["approve", "changes", "cancel", "retry"]
    comment: str | None = None
    kind: Literal["step", "tool"] = "step"
    tool: str | None = None
    from_step: str | None = None  # retry: re-run from this earlier step instead of the failed one


class Event(BaseModel):
    """One audit row: something that decided something — a human, an agent's tool call, a gate, the orchestrator."""

    id: int | None = None
    at: datetime = Field(default_factory=utcnow)
    kind: str  # filed | pause | approve | changes | cancel | retry | gate | escalate | tool | resume | done | failed
    task_id: str | None = None
    actor: str = "orchestrator"  # you | <agent> | orchestrator | system
    text: str
    data: dict[str, Any] = Field(default_factory=dict)
    trace_url: str | None = None


class Task(BaseModel):
    id: str = Field(default_factory=new_id)
    spec: TaskSpec
    state: TaskState = TaskState.queued
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    cursor: Cursor = Field(default_factory=Cursor)
    loops: int = 0
    max_loops: int = 3
    feedback: str | None = None  # input_context for the next attempt (gate feedback or a human comment)
    attempts: list[Attempt] = Field(default_factory=list)
    artifacts: Artifacts = Field(default_factory=Artifacts)
    pending: Pending | None = None
    decisions: list[Decision] = Field(default_factory=list)
    escalation: dict[str, Any] | None = None
    trace_id: str | None = None
    trace_span_id: str | None = None  # root observation of the task's Langfuse trace (attempts attach to it)
    # Step 11: the task's own clone of the target repository (None = the shared <project> directory, pre-step-11)
    workspace: str | None = None        # clone directory relative to the workspace root, e.g. tasks/<id>
    repo: str | None = None             # owner/name
    branch: str | None = None           # asdlc/<id>
    workspace_head: str | None = None   # the last ACCEPTED commit — a failed gate resets the clone to it
    workspace_base: str | None = None   # the accepted commit a step's first attempt started from — Testing diffs against it
    branch_url: str | None = None
    pr_url: str | None = None
    pr_number: int | None = None
    rollbacks: list[dict[str, Any]] = Field(default_factory=list)  # {attempt_n, step, to, from, writes, commits, at}
    workspace_removed: bool = False     # the clone was garbage-collected (the remote branch stays)

    @property
    def last_attempt(self) -> Attempt | None:
        return self.attempts[-1] if self.attempts else None

    def project_dir(self) -> str:
        """Where the agents work: the task's clone (step 11) or the shared project directory."""
        return self.workspace or self.spec.project

    def work_item(self) -> dict[str, Any] | None:
        """The plan task the engine is currently on (feature pipeline), else None."""
        plan = self.artifacts.plan
        if self.cursor.work_item is None or not plan:
            return None
        tasks = plan.get("tasks") or []
        return tasks[self.cursor.work_item] if self.cursor.work_item < len(tasks) else None

    def touch(self) -> None:
        self.updated_at = utcnow()
