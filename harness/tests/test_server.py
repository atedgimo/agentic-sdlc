"""Step 15: the adapter really is an A2A endpoint — driven by the orchestrator's OWN A2AClient.

If these pass, pointing CODER_A2A_URL at this server is all that is needed to swap the Coder; the engine, the gates
and the evaluators stay untouched.
"""

from __future__ import annotations

import time

import httpx
import pytest
from asdlc_orchestrator.a2a import A2AClient, final_text, history_to_events, summarize

import server as srv
from events import build_task

CALLS = [("write_file", {"path": "tasks/t1/calc.py", "content": "..."},
          {"path": "tasks/t1/calc.py", "created": False, "lines_added": 4, "lines_removed": 0}),
         ("run_pytest", {"path": "tasks/t1"}, {"passed": True, "summary": "5 passed", "output_tail": ""}),
         ("git_commit", {"message": "feat: multiply", "path": "tasks/t1"}, {"commit": "abc1234", "files": ["calc.py"]})]


def stub_runner(arm: str, prompt: str) -> dict:
    assert srv.project_dir_of(prompt) == "tasks/t1"
    task = build_task(CALLS, f"{arm} done.", usage={"input": 1000, "output": 200, "total": 1200})
    task["metadata"] = {"harness": arm, "steps": 4, "harness_cost_usd": 0.012}
    return task


def client_for(app, arm: str = "mini") -> tuple[A2AClient, httpx.AsyncClient]:
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://harness")
    return A2AClient(f"http://harness/a2a/{arm}/", client=http), http


PROMPT = "Project directory: tasks/t1\nWork item T1: Implement multiply\nFiles you may write (and nothing else): calc.py"


async def test_blocking_send_returns_a_task_the_orchestrator_can_read() -> None:
    a2a, http = client_for(srv.create_app(runner=stub_runner))
    try:
        task = await a2a.send_task(PROMPT)
    finally:
        await http.aclose()
    assert task["status"]["state"] == "completed"
    events = history_to_events(task)
    assert summarize(events)["tools"] == ["git_commit", "run_pytest", "write_file"]
    assert summarize(events)["usage"]["total"] == 1200
    assert final_text(task) == "mini done."


async def test_streaming_path_with_keepalives_then_tasks_get(monkeypatch) -> None:
    """send_task_live streams, then reads the finished task back with tasks/get — the path the engine actually uses."""
    monkeypatch.setattr(srv, "HEARTBEAT_SECONDS", 0.05)

    def slow(arm: str, prompt: str) -> dict:
        time.sleep(0.25)                      # long enough to force keepalive frames
        return stub_runner(arm, prompt)

    a2a, http = client_for(srv.create_app(runner=slow))
    try:
        task = await a2a.send_task_live(PROMPT)
    finally:
        await http.aclose()
    assert task["status"]["state"] == "completed" and len(history_to_events(task)) > 3
    assert summarize(history_to_events(task))["writes"] == ["tasks/t1/calc.py"]


async def test_a_harness_failure_becomes_a_failed_task_not_a_dead_stream() -> None:
    def boom(arm: str, prompt: str) -> dict:
        raise RuntimeError("no clone at '/workspace/tasks/t1'")

    a2a, http = client_for(srv.create_app(runner=boom))
    try:
        task = await a2a.send_task(PROMPT)
    finally:
        await http.aclose()
    assert task["status"]["state"] == "failed" and "no clone" in final_text(task)


@pytest.mark.parametrize("prompt, expected", [
    ("Project directory: tasks/ab12cd34\n(a git clone of x)", "tasks/ab12cd34"),
    ("Project directory: sample-project\nTask: g", "sample-project"),
    ("no project line here", ""),
])
def test_project_dir_parsing(prompt: str, expected: str) -> None:
    assert srv.project_dir_of(prompt) == expected


async def test_unknown_method_is_a_jsonrpc_error() -> None:
    app = srv.create_app(runner=stub_runner)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://harness") as http:
        r = await http.post("/a2a/mini/", json={"jsonrpc": "2.0", "id": "1", "method": "tasks/cancel", "params": {}})
        assert r.json()["error"]["code"] == -32601
        r = await http.get("/healthz")
        assert r.json()["status"] == "ok" and "mini" in r.json()["arms"]
