"""HTTP API end to end, fully offline: routing fake + no Langfuse keys."""

import time

import pytest
from fastapi.testclient import TestClient

from asdlc_orchestrator.app import create_app
from asdlc_orchestrator.registry import load_pipeline
from tests.fakes import FakeRouter, coder_result, testing_result


def test_api_end_to_end(make_orchestrator):
    orch = make_orchestrator(FakeRouter(coder=[coder_result()], testing=[testing_result()]))
    with TestClient(create_app(orch)) as client:
        h = client.get("/healthz").json()
        assert h["status"] == "ok" and h["repository"] == "json"
        r = client.post("/tasks", json={"goal": "make the tests pass"})
        assert r.status_code == 202
        task_id = r.json()["id"]
        for _ in range(50):  # the run is scheduled in-process; poll
            body = client.get(f"/tasks/{task_id}").json()
            if body["state"] in ("completed", "failed", "escalated"):
                break
            time.sleep(0.05)
        assert body["state"] == "completed" and body["loops"] == 0
        assert [a["step"] for a in body["attempts"]] == ["implement", "verify"]
        assert body["attempts"][1]["gate"]["passed"] is True and body["attempts"][1]["verdict"]["verdict"] == "pass"
        assert client.get("/tasks").json()[0]["id"] == task_id
        assert client.get("/tasks/missing").status_code == 404
        assert client.post("/tasks", json={"goal": ""}).status_code == 422
        assert client.post("/tasks", json={"goal": "x", "max_loops": 99}).status_code == 422
        agents = client.get("/agents").json()
        assert [s["step"] for s in agents["pipeline"]] == ["implement", "verify"]
        assert {a["name"] for a in agents["agents"]} == {"coder", "testing"} and "error" in agents["agents"][0]


def test_api_escalation_is_visible(make_orchestrator):
    orch = make_orchestrator(FakeRouter(coder=[coder_result()] * 3, testing=[testing_result(verdict="fail", feedback="nope")] * 3))
    with TestClient(create_app(orch)) as client:
        task_id = client.post("/tasks", json={"goal": "impossible", "max_loops": 1}).json()["id"]
        for _ in range(50):
            body = client.get(f"/tasks/{task_id}").json()
            if body["state"] in ("completed", "failed", "escalated"):
                break
            time.sleep(0.05)
        assert body["state"] == "escalated" and body["loops"] == 1 and "nope" in body["escalation"]["feedback"]


def test_default_pipeline_file_loads_and_env_override(monkeypatch):
    p = load_pipeline()
    assert [s.step for s in p.steps] == ["implement", "verify"] and p.max_loops == 3
    assert p.agent("testing").a2a_url.endswith("/kagent/testing/")
    monkeypatch.setenv("TESTING_A2A_URL", "http://127.0.0.1:30083/api/a2a/kagent/testing/")
    assert load_pipeline().agent("testing").a2a_url.startswith("http://127.0.0.1:30083")
    with pytest.raises(FileNotFoundError):
        load_pipeline("/nonexistent.yaml")
