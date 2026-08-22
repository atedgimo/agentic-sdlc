"""Shared fixtures: a real Coder A2A result, builders for synthetic A2A results, a routing fake client."""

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


@pytest.fixture(scope="session")
def a2a_result() -> dict[str, Any]:
    """A real Coder run (captured in step 4): 7 tool calls incl. a passing run_pytest, final report."""
    return json.loads(FIXTURE.read_text())["result"]


@pytest.fixture(scope="session")
def a2a_testing_result() -> dict[str, Any]:
    """A real Testing-agent run (captured in step 5): list_files, read_file x2, run_pytest, JSON verdict pass."""
    return json.loads(TESTING_FIXTURE.read_text())["result"]


@pytest.fixture
def pipeline() -> Pipeline:
    return Pipeline(
        agents={"coder": AgentRef(name="coder", a2a_url=A2A + "coder/"), "testing": AgentRef(name="testing", a2a_url=A2A + "testing/")},
        steps=[PipelineStep(step="implement", agent="coder", gate="coder_evidence", on_fail="implement", max_loops=3),
               PipelineStep(step="verify", agent="testing", gate="testing_verdict", on_fail="implement", max_loops=3)],
    )


@pytest.fixture
def make_orchestrator(tmp_path: Path, pipeline: Pipeline):
    async def _nosleep(_: float) -> None:
        return None

    def _make(router: FakeRouter | FakeA2A, **kw: Any) -> Orchestrator:
        repo = JsonFileRepository(tmp_path / "tasks.json")
        factory = router.client if hasattr(router, "client") else (lambda url: router)
        return Orchestrator(repo, pipeline, client_factory=factory, sleep=_nosleep, **kw)

    return _make
