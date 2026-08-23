"""Shared fixtures: real A2A results, the declared graph with both pipelines, an orchestrator factory."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from asdlc_orchestrator.registry import AgentRef, Pipeline, PipelineStep
from asdlc_orchestrator.service import Orchestrator
from asdlc_orchestrator.store import JsonFileRepository
from tests.fakes import FakeA2A, FakeRouter  # noqa: F401  (re-exported for tests)

FIXTURE = Path(__file__).parent / "fixtures" / "a2a_task.json"
TESTING_FIXTURE = Path(__file__).parent / "fixtures" / "a2a_testing_task.json"
A2A = "http://127.0.0.1:9/api/a2a/kagent/"
AGENTS = ["pdm", "architect", "techlead", "coder", "testing"]


@pytest.fixture(scope="session")
def a2a_result() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text())["result"]


@pytest.fixture(scope="session")
def a2a_testing_result() -> dict[str, Any]:
    return json.loads(TESTING_FIXTURE.read_text())["result"]


def make_pipeline(approval: bool = True) -> Pipeline:
    return Pipeline(
        agents={a: AgentRef(name=a, a2a_url=f"{A2A}{a}/") for a in AGENTS},
        pipelines={
            "feature": [
                PipelineStep(step="spec", agent="pdm", gate="spec_schema", artifact_kind="spec", artifact_path="docs/spec.json",
                             on_fail="spec", max_loops=2, approval=approval),
                PipelineStep(step="design", agent="architect", gate="adr_schema", artifact_kind="adr",
                             artifact_path="docs/adr/0001-decision.json", on_fail="design", max_loops=2, approval=approval),
                PipelineStep(step="plan", agent="techlead", gate="plan_schema", artifact_kind="plan", artifact_path="docs/plan.json",
                             on_fail="plan", max_loops=2, approval=approval),
                PipelineStep(step="implement", agent="coder", gate="coder_scope", on_fail="implement", max_loops=3,
                             per_work_item=True, approval=approval),
                PipelineStep(step="verify", agent="testing", gate="testing_verdict", on_fail="implement", max_loops=3,
                             per_work_item=True, approval=approval),
            ],
            "code": [
                PipelineStep(step="implement", agent="coder", gate="coder_evidence", on_fail="implement", max_loops=3),
                PipelineStep(step="verify", agent="testing", gate="testing_verdict", on_fail="implement", max_loops=3),
            ],
        },
    )


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite must not depend on the developer's shell: a sourced .env (TARGET_REPO, Langfuse keys, WORKSPACE_API_URL…)
    would turn fakes into real clients. Tests that need one of these set it themselves."""
    for k in ("TARGET_REPO", "TARGET_BASE", "WORKSPACE_API_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL",
              "LANGFUSE_PUBLIC_URL", "LANGFUSE_PROJECT", "LANGFUSE_PROJECT_ID", "PGHOST", "STATE_PATH", "PIPELINE_PATH", "DEMO_COST",
              "DEMO_CLUSTER", "DEMO_DELAY", "DEMO_TESTING_FAIL_FIRST", "DEMO_TOOL_APPROVAL", "SSE_DROP_EVERY", "CODER_MODEL"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def pipeline() -> Pipeline:
    return make_pipeline()


@pytest.fixture
def make_orchestrator(tmp_path: Path, pipeline: Pipeline):
    async def _nosleep(_: float) -> None:
        return None

    def _make(router: FakeRouter | FakeA2A, **kw: Any) -> Orchestrator:
        repo = JsonFileRepository(tmp_path / "tasks.json")
        factory = router.client if hasattr(router, "client") else (lambda url: router)
        return Orchestrator(repo, pipeline, client_factory=factory, sleep=_nosleep, **kw)

    return _make
