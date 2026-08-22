"""The declared relationship graph: which agents exist and how the steps chain.

Loaded from config/pipeline.yaml (a ConfigMap rendered from chart values in-cluster).
Agents never call each other; the orchestrator walks `pipeline` and talks to each
agent over A2A. A step may declare a deterministic `gate` and where to go `on_fail`
(the Coder↔Testing loop), bounded by `max_loops` consecutive failures.
Env overrides `<AGENT>_A2A_URL` make local runs against the NodePort easy.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

from .gates import GATES

DEFAULT_PIPELINE_PATH = Path(__file__).resolve().parent.parent / "config" / "pipeline.yaml"


class AgentRef(BaseModel):
    name: str
    a2a_url: str


class PipelineStep(BaseModel):
    step: str
    agent: str
    gate: str | None = None      # name in gates.GATES; None = no gate (always passes)
    on_fail: str | None = None   # step to jump back to when the gate fails; None = task fails
    max_loops: int = Field(default=3, ge=0, le=10)


class Pipeline(BaseModel):
    agents: dict[str, AgentRef] = Field(default_factory=dict)
    steps: list[PipelineStep] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> "Pipeline":
        names = {s.step for s in self.steps}
        for s in self.steps:
            if s.agent not in self.agents:
                raise ValueError(f"pipeline step {s.step!r} references unknown agent {s.agent!r}")
            if s.gate is not None and s.gate not in GATES:
                raise ValueError(f"pipeline step {s.step!r} references unknown gate {s.gate!r} (known: {sorted(GATES)})")
            if s.on_fail is not None and s.on_fail not in names:
                raise ValueError(f"pipeline step {s.step!r}: on_fail {s.on_fail!r} is not a step")
        return self

    def agent(self, name: str) -> AgentRef | None:
        return self.agents.get(name)

    def step_index(self, name: str) -> int:
        return next(i for i, s in enumerate(self.steps) if s.step == name)

    @property
    def max_loops(self) -> int:
        return max((s.max_loops for s in self.steps if s.on_fail), default=0)


def load_pipeline(path: str | os.PathLike[str] | None = None) -> Pipeline:
    p = Path(path or os.environ.get("PIPELINE_PATH") or DEFAULT_PIPELINE_PATH)
    raw = yaml.safe_load(p.read_text()) or {}
    agents = {name: AgentRef(name=name, a2a_url=cfg["a2a_url"]) for name, cfg in (raw.get("agents") or {}).items()}
    for name, ref in agents.items():  # env override, e.g. CODER_A2A_URL
        override = os.environ.get(f"{name.upper().replace('-', '_')}_A2A_URL")
        if override:
            agents[name] = ref.model_copy(update={"a2a_url": override})
    steps = [PipelineStep(**s) for s in (raw.get("pipeline") or [])]
    return Pipeline(agents=agents, steps=steps)
