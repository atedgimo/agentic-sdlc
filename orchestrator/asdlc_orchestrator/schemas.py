"""The contracts between agents (the brief's "shared contracts": spec / ADR / task plan).

These pydantic models are the single source of truth: the orchestrator injects their JSON
schema into the agents' prompts, validates what the agents echo back (the artifact gates),
and stores the validated artifact on the task. Downstream agents also read the same
documents from the workspace (docs/spec.json, docs/adr/…, docs/plan.json).
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field


class UserStory(BaseModel):
    as_a: str = Field(min_length=1)
    i_want: str = Field(min_length=1)
    so_that: str = Field(min_length=1)


class AcceptanceCriterion(BaseModel):
    id: str = Field(min_length=1, description="Stable id, e.g. AC-1")
    given: str = Field(min_length=1)
    when: str = Field(min_length=1)
    then: str = Field(min_length=1)


class Spec(BaseModel):
    """PDM output: what must be built, in testable terms."""

    title: str = Field(min_length=3)
    problem: str = Field(min_length=10)
    user_stories: list[UserStory] = Field(min_length=1)
    acceptance_criteria: list[AcceptanceCriterion] = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class Option(BaseModel):
    name: str = Field(min_length=1)
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)


class Interface(BaseModel):
    name: str = Field(min_length=1)
    signature: str = Field(min_length=1, description="e.g. power(base: float, exponent: float) -> float")
    description: str = Field(min_length=1)


class ADR(BaseModel):
    """Architect output: an Architecture Decision Record."""

    title: str = Field(min_length=3)
    status: Literal["proposed", "accepted"] = "proposed"
    context: str = Field(min_length=10)
    options: list[Option] = Field(min_length=2)
    decision: str = Field(min_length=10)
    consequences: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    interfaces: list[Interface] = Field(min_length=1)
    files_touched: list[str] = Field(default_factory=list)


class WorkItem(BaseModel):
    id: str = Field(min_length=1, description="e.g. T1")
    title: str = Field(min_length=3)
    description: str = Field(min_length=10)
    files_allowed: list[str] = Field(min_length=1, description="Paths relative to the project dir the Coder may write")
    acceptance_criteria: list[str] = Field(min_length=1, description="Checkable statements, ideally test names")
    depends_on: list[str] = Field(default_factory=list)


class Standards(BaseModel):
    coverage_min: int | None = Field(default=None, ge=0, le=100)
    lint: bool | None = None


class Plan(BaseModel):
    """Tech Lead output: the ADR broken into bounded tasks."""

    tasks: list[WorkItem] = Field(min_length=1, max_length=3)
    standards: Standards = Field(default_factory=Standards)


ARTIFACTS: dict[str, type[BaseModel]] = {"spec": Spec, "adr": ADR, "plan": Plan}
REQUIRED_KEY: dict[str, str] = {"spec": "acceptance_criteria", "adr": "decision", "plan": "tasks"}


def schema_text(kind: str) -> str:
    """Compact JSON schema for prompts (no titles/descriptions noise beyond what helps the model)."""
    schema = ARTIFACTS[kind].model_json_schema()
    return json.dumps(schema, separators=(",", ":"))
