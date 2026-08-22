"""State machine (service) and HTTP API, fully offline: FakeA2A + no Langfuse keys."""

import time

import pytest
from fastapi.testclient import TestClient

from asdlc_orchestrator.app import create_app
from asdlc_orchestrator.models import TaskSpec, TaskState
from asdlc_orchestrator.registry import load_pipeline
from asdlc_orchestrator.service import compose_task_text
from tests.conftest import FakeA2A


async def test_run_task_completes_with_summary_and_report(make_orchestrator, a2a_result):
    fake = FakeA2A(result=a2a_result)
    orch = make_orchestrator(fake)
    task = orch.create(TaskSpec(goal="make the tests pass"))
    assert task.state is TaskState.queued

    done = await orch.run_task(task.id)
    assert done.state is TaskState.completed
    a = done.last_attempt
    assert a.n == 1 and a.agent == "coder" and a.a2a_state == "completed" and a.finished_at
    assert a.summary["tool_calls"] == 7 and a.summary["usage"]["total"] > 0 and a.summary["seconds"] >= 0
    assert "passed" in a.report.lower()
    assert fake.calls == [compose_task_text(task.spec)]
    assert "Project directory: sample-project" in fake.calls[0]
    # persisted
    assert orch.repo.get(task.id).state is TaskState.completed


async def test_run_task_marks_transport_errors_failed(make_orchestrator):
    orch = make_orchestrator(FakeA2A(error=RuntimeError("boom")))
    task = orch.create(TaskSpec(goal="x"))
    done = await orch.run_task(task.id)
    assert done.state is TaskState.failed
    assert done.last_attempt.error == "RuntimeError: boom"


async def test_unknown_agent_fails_without_calling_anything(make_orchestrator):
    fake = FakeA2A(result={})
    orch = make_orchestrator(fake)
    task = orch.create(TaskSpec(goal="x", agent="nope"))
    done = await orch.run_task(task.id)
    assert done.state is TaskState.failed and "unknown agent" in done.last_attempt.error
    assert fake.calls == []


async def test_agent_non_completed_state_is_failed(make_orchestrator, a2a_result):
    bad = dict(a2a_result) | {"status": {"state": "failed"}}
    orch = make_orchestrator(FakeA2A(result=bad))
    done = await orch.run_task(orch.create(TaskSpec(goal="x")).id)
    assert done.state is TaskState.failed and "state 'failed'" in done.last_attempt.error


async def test_run_task_is_idempotent_after_completion(make_orchestrator, a2a_result):
    fake = FakeA2A(result=a2a_result)
    orch = make_orchestrator(fake)
    task = orch.create(TaskSpec(goal="x"))
    await orch.run_task(task.id)
    await orch.run_task(task.id)
    assert len(fake.calls) == 1 and len(orch.repo.get(task.id).attempts) == 1


def test_api_end_to_end(make_orchestrator, a2a_result):
    orch = make_orchestrator(FakeA2A(result=a2a_result))
    with TestClient(create_app(orch)) as client:
        assert client.get("/healthz").json()["status"] == "ok"
        r = client.post("/tasks", json={"goal": "make the tests pass"})
        assert r.status_code == 202
        task_id = r.json()["id"]
        for _ in range(50):  # the run is scheduled in-process; poll
            body = client.get(f"/tasks/{task_id}").json()
            if body["state"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert body["state"] == "completed"
        assert body["attempts"][0]["summary"]["tool_calls"] == 7
        assert client.get("/tasks").json()[0]["id"] == task_id
        assert client.get("/tasks/missing").status_code == 404
        assert client.post("/tasks", json={"goal": ""}).status_code == 422
        agents = client.get("/agents").json()
        assert agents["pipeline"] == [{"step": "implement", "agent": "coder"}]
        assert agents["agents"][0]["name"] == "coder" and "error" in agents["agents"][0]  # unreachable in tests


def test_default_pipeline_file_loads_and_env_override(monkeypatch):
    p = load_pipeline()
    assert p.agent("coder").a2a_url.startswith("http://kagent-controller.kagent")
    monkeypatch.setenv("CODER_A2A_URL", "http://127.0.0.1:30083/api/a2a/kagent/coder/")
    assert load_pipeline().agent("coder").a2a_url.startswith("http://127.0.0.1:30083")
    with pytest.raises(FileNotFoundError):
        load_pipeline("/nonexistent.yaml")
