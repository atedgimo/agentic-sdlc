"""The declared relationship graph: agents, and the pipelines that chain them.

Loaded from config/pipeline.yaml (a ConfigMap rendered from chart values in-cluster).
Agents never call each other; the orchestrator walks a pipeline's steps and talks to each
agent over A2A. A step may declare a deterministic `gate`, where to go `on_fail` (loop,
bounded by `max_loops`), whether a human must `approval` the result before moving on,
whether it runs `per_work_item` of the plan, and which `artifact_kind` it must produce.
Env overrides `<AGENT>_A2A_URL` make local runs against the NodePort easy.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .gates import GATES
from .schemas import ARTIFACTS

DEFAULT_PIPELINE_PATH = Path(__file__).resolve().parent.parent / "config" / "pipeline.yaml"


class AgentRef(BaseModel):
    name: str
    a2a_url: str


class PipelineStep(BaseModel):
    step: str
    agent: str
    gate: str | None = None          # name in gates.GATES; None = always passes
    on_fail: str | None = None       # step to jump back to when the gate fails; None = task fails
    max_loops: int = Field(default=3, ge=0, le=10)
    approval: bool = False           # HITL: pause for a human after this step's gate passes
    per_work_item: bool = False      # run once per plan.tasks[i] (the implement/verify block)
    artifact_kind: str | None = None  # spec | adr | plan — validated by the gate, stored on the task
    artifact_path: str | None = None  # where the agent must write it (relative to the project dir)
    # HITL (step 8): who answers a tool call that kagent paused on (`requireApproval` on the Agent CRD);
    # unlisted tools → human. See policy.py.
    tool_policy: dict[str, Literal["human", "auto", "scope"]] = Field(default_factory=dict)


class Pipeline(BaseModel):
    agents: dict[str, AgentRef] = Field(default_factory=dict)
    pipelines: dict[str, list[PipelineStep]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> "Pipeline":
        for name, steps in self.pipelines.items():
            names = {s.step for s in steps}
            for s in steps:
                if s.agent not in self.agents:
                    raise ValueError(f"pipeline {name!r} step {s.step!r} references unknown agent {s.agent!r}")
                if s.gate is not None and s.gate not in GATES:
                    raise ValueError(f"pipeline {name!r} step {s.step!r}: unknown gate {s.gate!r} (known: {sorted(GATES)})")
                if s.on_fail is not None and s.on_fail not in names:
                    raise ValueError(f"pipeline {name!r} step {s.step!r}: on_fail {s.on_fail!r} is not a step")
                if s.artifact_kind is not None and s.artifact_kind not in ARTIFACTS:
                    raise ValueError(f"pipeline {name!r} step {s.step!r}: unknown artifact_kind {s.artifact_kind!r}")
            block = [i for i, s in enumerate(steps) if s.per_work_item]
            if block and block != list(range(block[0], block[0] + len(block))):
                raise ValueError(f"pipeline {name!r}: per_work_item steps must be contiguous")
        return self

    # ---- lookups -----------------------------------------------------------------
    def agent(self, name: str) -> AgentRef | None:
        return self.agents.get(name)

    def steps_for(self, pipeline: str) -> list[PipelineStep]:
        if pipeline not in self.pipelines:
            raise KeyError(f"unknown pipeline {pipeline!r} (known: {sorted(self.pipelines)})")
        return self.pipelines[pipeline]

    def step_index(self, pipeline: str, name: str) -> int:
        return next(i for i, s in enumerate(self.steps_for(pipeline)) if s.step == name)

    def max_loops(self, pipeline: str) -> int:
        return max((s.max_loops for s in self.steps_for(pipeline) if s.on_fail), default=0)

    @property
    def steps(self) -> list[PipelineStep]:  # backwards-compatible: the plain code pipeline
        return self.pipelines.get("code", [])


def load_pipeline(path: str | os.PathLike[str] | None = None) -> Pipeline:
    p = Path(path or os.environ.get("PIPELINE_PATH") or DEFAULT_PIPELINE_PATH)
    raw = yaml.safe_load(p.read_text()) or {}
    agents = {name: AgentRef(name=name, a2a_url=cfg["a2a_url"]) for name, cfg in (raw.get("agents") or {}).items()}
    for name, ref in agents.items():  # env override, e.g. CODER_A2A_URL
        override = os.environ.get(f"{name.upper().replace('-', '_')}_A2A_URL")
        if override:
            agents[name] = ref.model_copy(update={"a2a_url": override})
    pipelines: dict[str, list[PipelineStep]] = {}
    if raw.get("pipelines"):
        pipelines = {n: [PipelineStep(**s) for s in steps] for n, steps in raw["pipelines"].items()}
    elif raw.get("pipeline"):  # legacy single-pipeline layout (steps 4–5)
        pipelines = {"code": [PipelineStep(**s) for s in raw["pipeline"]]}
    return Pipeline(agents=agents, pipelines=pipelines)
