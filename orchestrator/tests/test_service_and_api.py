"""HTTP API end to end, fully offline: routing fake + no Langfuse keys."""

import time

import pytest
from fastapi.testclient import TestClient

from asdlc_orchestrator.app import create_app
from asdlc_orchestrator.registry import load_pipeline
from tests.fakes import FakeRouter, artifact_result, coder_result, testing_result

MD = "---\ntitle: Add power and sqrt\nconstraints: [no new dependencies]\n---\nThe calculator needs power() and sqrt() with validation.\n"


def _wait(client, task_id, states=("completed", "failed", "escalated", "awaiting_approval", "cancelled")):
    for _ in range(100):
        body = client.get(f"/tasks/{task_id}").json()
        if body["state"] in states:
            return body
        time.sleep(0.05)
    raise AssertionError(f"task did not settle: {body['state']}")


def test_code_pipeline_api(make_orchestrator):
    orch = make_orchestrator(FakeRouter(coder=[coder_result()], testing=[testing_result()]))
    with TestClient(create_app(orch)) as client:
        h = client.get("/healthz").json()
        assert h["status"] == "ok" and h["repository"] == "json" and h["awaiting_approval"] == 0
        r = client.post("/tasks", json={"goal": "make the tests pass"})
        assert r.status_code == 202 and r.json()["pipeline"] == "code"
        body = _wait(client, r.json()["id"])
        assert body["state"] == "completed" and [a["step"] for a in body["attempts"]] == ["implement", "verify"]
        assert client.get("/tasks/missing").status_code == 404
        assert client.post("/tasks", json={"goal": ""}).status_code == 422
        assert client.post("/tasks", json={"goal": "x", "pipeline": "nope"}).status_code == 422
        agents = client.get("/agents").json()
        assert set(agents["pipelines"]) == {"feature", "code"} and len(agents["agents"]) == 5


def test_feature_api_with_hitl(make_orchestrator):
    orch = make_orchestrator(FakeRouter(pdm=[artifact_result("spec")] * 2, architect=[artifact_result("adr")],
                                        techlead=[artifact_result("plan")],
                                        coder=[coder_result(writes=["calc.py", "tests/test_power.py"]), coder_result(writes=["calc.py", "tests/test_sqrt.py"])],
                                        testing=[testing_result(), testing_result()]))
    with TestClient(create_app(orch)) as client:
        r = client.post("/features/markdown", content=MD, headers={"content-type": "text/markdown"}, params={"source_ref": "requests/x.md"})
        assert r.status_code == 202 and r.json()["pipeline"] == "feature"
        task_id = r.json()["id"]
        body = _wait(client, task_id)
        assert body["state"] == "awaiting_approval" and body["pending"]["step"] == "spec" and body["artifacts"]["spec"]["title"]
        assert body["spec"]["request"]["source"] == "file" and body["spec"]["request"]["source_ref"] == "requests/x.md"
        assert client.get("/tasks", params={"state": "awaiting_approval"}).json()[0]["id"] == task_id
        assert client.get("/healthz").json()["awaiting_approval"] == 1
        # request changes → spec re-runs; then approve through the rest
        r = client.post(f"/tasks/{task_id}/decision", json={"decision": "changes", "comment": "add AC for negatives"})
        assert r.status_code == 200
        body = _wait(client, task_id)
        assert body["pending"]["step"] == "spec" and "add AC for negatives" in body["attempts"][1]["input_context"]
        for _ in range(8):
            assert client.post(f"/tasks/{task_id}/decision", json={"decision": "approve"}).status_code == 200
            body = _wait(client, task_id)
            if body["state"] == "completed":
                break
        assert body["state"] == "completed" and len(body["decisions"]) == 8  # 1 change + 7 approvals
        assert client.post(f"/tasks/{task_id}/decision", json={"decision": "approve"}).status_code == 409
        assert client.post(f"/tasks/{task_id}/decision", json={"decision": "bogus"}).status_code == 422
        assert client.post("/features/markdown", content="too short", headers={"content-type": "text/markdown"}).status_code == 422
        r = client.post("/features", json={"title": "Another feature", "description": "Long enough description text."}, params={"auto_approve": "true"})
        assert r.status_code == 202


def test_default_pipeline_file_loads_and_env_override(monkeypatch):
    p = load_pipeline()
    assert set(p.pipelines) == {"feature", "code"} and [s.step for s in p.steps_for("feature")] == ["spec", "design", "plan", "implement", "verify"]
    assert p.max_loops("feature") == 3 and p.steps_for("feature")[0].approval and p.steps_for("feature")[3].per_work_item
    monkeypatch.setenv("PDM_A2A_URL", "http://127.0.0.1:30083/api/a2a/kagent/pdm/")
    assert load_pipeline().agent("pdm").a2a_url.startswith("http://127.0.0.1:30083")
    with pytest.raises(FileNotFoundError):
        load_pipeline("/nonexistent.yaml")
