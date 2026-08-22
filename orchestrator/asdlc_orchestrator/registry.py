"""The declared relationship graph: which agents exist and in which order they run.

Loaded from config/pipeline.yaml (a ConfigMap in-cluster). Agents never call
each other; the orchestrator walks `pipeline` and talks to each agent over A2A.
Env overrides `<AGENT>_A2A_URL` make local runs against the NodePort easy.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

DEFAULT_PIPELINE_PATH = Path(__file__).resolve().parent.parent / "config" / "pipeline.yaml"


class AgentRef(BaseModel):
    name: str
    a2a_url: str


class PipelineStep(BaseModel):
    step: str
    agent: str


class Pipeline(BaseModel):
    agents: dict[str, AgentRef] = Field(default_factory=dict)
    steps: list[PipelineStep] = Field(default_factory=list)

    def agent(self, name: str) -> AgentRef | None:
        return self.agents.get(name)


def load_pipeline(path: str | os.PathLike[str] | None = None) -> Pipeline:
    p = Path(path or os.environ.get("PIPELINE_PATH") or DEFAULT_PIPELINE_PATH)
    raw = yaml.safe_load(p.read_text()) or {}
    agents = {name: AgentRef(name=name, a2a_url=cfg["a2a_url"]) for name, cfg in (raw.get("agents") or {}).items()}
    for name, ref in agents.items():  # env override, e.g. CODER_A2A_URL
        override = os.environ.get(f"{name.upper().replace('-', '_')}_A2A_URL")
        if override:
            agents[name] = ref.model_copy(update={"a2a_url": override})
    steps = [PipelineStep(**s) for s in (raw.get("pipeline") or [])]
    for s in steps:
        if s.agent not in agents:
            raise ValueError(f"pipeline step {s.step!r} references unknown agent {s.agent!r}")
    return Pipeline(agents=agents, steps=steps)
