"""Shared fixtures: a real A2A result captured from the Coder, a fake A2A client, an orchestrator factory."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from asdlc_orchestrator.registry import AgentRef, Pipeline, PipelineStep
from asdlc_orchestrator.service import Orchestrator
from asdlc_orchestrator.store import JsonFileRepository

FIXTURE = Path(__file__).parent / "fixtures" / "a2a_task.json"


@pytest.fixture(scope="session")
def a2a_result() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text())["result"]


class FakeA2A:
    """Stands in for A2AClient: returns a canned result, or raises."""

    def __init__(self, result: dict[str, Any] | None = None, error: Exception | None = None):
        self.result, self.error, self.calls = result, error, []

    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]:
        self.calls.append(text)
        if self.error:
            raise self.error
        assert self.result is not None
        return self.result


@pytest.fixture
def pipeline() -> Pipeline:
    return Pipeline(
        agents={"coder": AgentRef(name="coder", a2a_url="http://127.0.0.1:9/api/a2a/kagent/coder/")},
        steps=[PipelineStep(step="implement", agent="coder")],
    )


@pytest.fixture
def make_orchestrator(tmp_path: Path, pipeline: Pipeline):
    def _make(fake: FakeA2A) -> Orchestrator:
        repo = JsonFileRepository(tmp_path / "tasks.json")
        return Orchestrator(repo, pipeline, client_factory=lambda url: fake)

    return _make
