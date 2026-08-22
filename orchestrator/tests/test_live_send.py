"""Live A2A path: non-blocking message/send + tasks/get polling with per-tool progress; fallback in the engine."""

from __future__ import annotations

import json

import httpx
import pytest

from asdlc_orchestrator.a2a import A2AClient, A2AError
from asdlc_orchestrator.models import TaskSpec
from asdlc_orchestrator.service import Orchestrator, _tool_line
from asdlc_orchestrator.store import MemoryRepository
from tests.conftest import make_pipeline
from tests.fakes import artifact_result
from tests.fakes import FakeRouter, _call, _resp, build_result, coder_result, testing_result

TOOLS = [("read_file", {"path": "a.py"}, "x"), ("write_file", {"path": "a.py", "content": "y"}, {"path": "a.py"}),
         ("run_pytest", {"path": "."}, {"passed": True, "summary": "3 passed"})]


def status_update(task_id: str, state: str, parts: list | None, role: str = "agent", final: bool = False) -> dict:
    ev = {"kind": "status-update", "taskId": task_id, "contextId": "ctx", "final": final, "status": {"state": state}}
    if parts is not None:
        ev["status"]["message"] = {"kind": "message", "role": role, "messageId": "m", "taskId": task_id, "parts": parts}
    return ev


def sse_body(events: list[dict]) -> bytes:
    return "".join(f"data: {json.dumps({'jsonrpc': '2.0', 'id': 'x', 'result': e})}\n\n" for e in events).encode()


def make_transport(final_state: str = "completed", sse: bool = True, break_after: int | None = None):
    """A fake kagent: message/stream answers with the events of one run (a user echo, two tool calls with their
    responses, a final text, the final status); tasks/get returns the full task."""
    calls = {"stream": 0, "get": 0, "resubscribe": 0}
    events = [
        status_update("task-1", "submitted", [{"kind": "text", "text": "task"}], role="user"),
        status_update("task-1", "working", None),
        status_update("task-1", "working", [_call("read_file", {"path": "a.py"}, "c1")]),
        status_update("task-1", "working", [_resp("read_file", "x", "c1")]),
        status_update("task-1", "working", [_call("run_pytest", {"path": "."}, "c2")]),
        status_update("task-1", "working", [_resp("run_pytest", {"passed": True, "summary": "3 passed"}, "c2")]),
        status_update("task-1", "working", [{"kind": "text", "text": "done"}]),
        status_update("task-1", final_state, None, final=True),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] == "message/stream":
            calls["stream"] += 1
            assert request.headers["accept"] == "text/event-stream"
            if not sse:  # a server that answers plain JSON instead of a stream
                return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"kind": "task", "id": "task-1", "status": {"state": "completed"}}})
            chunk = events[:break_after] if break_after else events
            content = sse_body(chunk) + (b"data: {not json\n\n" if break_after else b"")
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=content)
        if body["method"] == "tasks/resubscribe":
            calls["resubscribe"] += 1
            assert body["params"] == {"id": "task-1"}
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse_body(events[break_after or 0:]))
        assert body["method"] == "tasks/get" and body["params"] == {"id": "task-1"}
        calls["get"] += 1
        result = build_result(TOOLS, "done", state=final_state)
        result["id"] = "task-1"
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    return httpx.MockTransport(handler), calls


async def collect(client: A2AClient, **kw):
    seen: list[str] = []

    async def on_progress(e):
        seen.append(e["name"] + ("" if e["response"] is None else " ✓"))

    result = await client.send_task_live("do it", on_progress, **kw)
    return result, seen


async def test_send_task_live_streams_tool_calls_then_reads_the_task():
    transport, calls = make_transport()
    result, seen = await collect(A2AClient("http://agent/", client=httpx.AsyncClient(transport=transport)))
    assert result["status"]["state"] == "completed" and len(result["history"]) > 3
    assert seen == ["read_file", "run_pytest", "run_pytest ✓"]  # each call as it appears; pytest's result echoed
    assert calls == {"stream": 1, "get": 1, "resubscribe": 0}


async def test_send_task_live_returns_when_the_run_ends_even_if_the_task_stays_working():
    transport, calls = make_transport(final_state="working")  # kagent: no final text → task never 'completed'
    result, seen = await collect(A2AClient("http://agent/", client=httpx.AsyncClient(transport=transport)))
    assert result["status"]["state"] == "working" and seen[0] == "read_file"
    assert calls["get"] == 1


async def test_send_task_live_reattaches_after_a_broken_stream():
    transport, calls = make_transport(break_after=3)
    result, seen = await collect(A2AClient("http://agent/", client=httpx.AsyncClient(transport=transport)))
    assert result["status"]["state"] == "completed"
    assert seen == ["read_file", "run_pytest", "run_pytest ✓"]  # nothing duplicated, nothing lost
    assert calls == {"stream": 1, "get": 1, "resubscribe": 1}


async def test_send_task_live_raises_when_streaming_is_unsupported():
    transport, _ = make_transport(sse=False)
    client = A2AClient("http://agent/", client=httpx.AsyncClient(transport=transport))
    with pytest.raises(A2AError, match="streaming not supported"):
        await client.send_task_live("do it", None)


def test_tool_line():
    assert _tool_line({"name": "write_file", "args": {"path": "sample-project/calc.py"}}) == "write_file sample-project/calc.py"
    assert _tool_line({"name": "run_pytest", "args": {"path": "p"}, "response": {"summary": "2 failed, 3 passed"}}) == "run_pytest p — 2 failed, 3 passed"
    assert _tool_line({"name": "git_commit", "args": {"message": "fix"}, "response": {"commit": "abc"}}) == "git_commit fix → abc"
    assert _tool_line({"name": "git_commit", "args": {"message": "m" * 100}}) == "git_commit " + "m" * 77 + "…"


def test_status_lines_are_not_repeated():
    from asdlc_orchestrator.models import Task, TaskSpec as _Spec
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False), client_factory=lambda url: None)
    task = Task(spec=_Spec(goal="g"))
    orch._status(task, "coder · git_commit sample-project")
    orch._status(task, "coder · git_commit sample-project")  # the echo carried nothing new
    orch._status(task, "coder · git_commit sample-project → abc1234")
    assert [e["text"] for e in orch.hub.replay(0)] == ["coder · git_commit sample-project", "coder · git_commit sample-project → abc1234"]


class LiveFakeClient:
    """send_task_live streams progress; a broken variant raises so the engine must fall back to send_task."""

    def __init__(self, router: FakeRouter, agent: str, broken: bool):
        self.router, self.agent, self.broken = router, agent, broken

    async def send_task(self, text: str, blocking: bool = True):
        self.router.calls.append((self.agent, "blocking"))
        return self.router.queues[self.agent].pop(0)

    async def send_task_live(self, text: str, on_progress):
        if self.broken:
            raise RuntimeError("tasks/get unsupported")
        self.router.calls.append((self.agent, "live"))
        result = self.router.queues[self.agent].pop(0)
        await on_progress({"name": "write_file", "args": {"path": "sample-project/calc.py"}})
        return result


@pytest.mark.parametrize("broken", [False, True])
async def test_engine_uses_live_path_and_falls_back(broken):
    router = FakeRouter(coder=[coder_result()], testing=[testing_result()])
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False),
                        client_factory=lambda url: LiveFakeClient(router, url.rstrip("/").rsplit("/", 1)[-1], broken), retry_backoff=0.0)
    await orch.repo.init()
    task = await orch.create(TaskSpec(goal="g", pipeline="code"))
    task = await orch.run_task(task.id)
    assert task.state == "completed"
    modes = {m for _, m in router.calls}
    assert modes == ({"blocking"} if broken else {"live"})
    statuses = [e["text"] for e in orch.hub.replay(0) if e["type"] == "status"]
    assert ("coder · write_file sample-project/calc.py" in statuses) is (not broken)
    assert any(s.startswith("coder · implementing") for s in statuses)
    assert any("completed" in s for s in statuses)
    kinds = [e["type"] for e in orch.hub.replay(0)]
    assert "task" in kinds and "status" in kinds


async def test_engine_accepts_a_run_that_did_work_but_ended_without_text():
    """kagent leaves such a task `working` with an empty final text — not a silent failure, no re-run."""
    calls = [("read_file", {"path": "sample-project/calc.py"}, "..."),
             ("write_file", {"path": "sample-project/calc.py", "content": "x"}, {"path": "sample-project/calc.py"}),
             ("run_pytest", {"path": "sample-project"}, {"passed": True, "exit_code": 0, "summary": "5 passed", "output_tail": ""}),
             ("git_commit", {"message": "fix", "path": "sample-project"}, {"commit": "abc1234", "files": ["calc.py"]})]
    router = FakeRouter(coder=[build_result(calls, "", state="working")], testing=[testing_result()])
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False), client_factory=router.client, retry_backoff=0.0)
    await orch.repo.init()
    task = await orch.create(TaskSpec(goal="g", pipeline="code"))
    task = await orch.run_task(task.id)
    assert [a for a, _ in router.calls] == ["coder", "testing"]  # exactly one Coder run
    assert task.state == "completed" and task.attempts[0].a2a_state == "working"


async def test_loops_reset_when_the_pipeline_moves_to_a_new_step():
    router = FakeRouter(pdm=[artifact_result("spec", artifact={"title": "incomplete"}), artifact_result("spec")],
                        architect=[artifact_result("adr")], techlead=[artifact_result("plan")],
                        coder=[coder_result(), coder_result()], testing=[testing_result(), testing_result()])
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False), client_factory=router.client, retry_backoff=0.0)
    await orch.repo.init()
    task = await orch.create(TaskSpec(request=__import__("asdlc_orchestrator.models", fromlist=["FeatureRequest"]).FeatureRequest(
        title="Power", description="add power() to the calculator")))
    task = await orch.run_task(task.id)
    assert task.state == "completed"
    snapshots = [e["task"] for e in orch.hub.replay(0) if e["type"] == "task"]
    at_design = [t for t in snapshots if t["attempts"] and t["attempts"][-1]["step"] == "design"]
    assert at_design and all(t["loops"] == 0 for t in at_design)  # the spec's loop is not charged to later steps
    assert any(t["loops"] == 1 for t in snapshots if t["attempts"][-1]["step"] == "spec")
