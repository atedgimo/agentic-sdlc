"""Live A2A path: non-blocking message/send + tasks/get polling with per-tool progress; fallback in the engine."""

from __future__ import annotations

import json

import httpx
import pytest

from asdlc_orchestrator.a2a import A2AClient, A2AError
from asdlc_orchestrator.service import Orchestrator, _tool_line
from asdlc_orchestrator.store import MemoryRepository
from tests.conftest import make_pipeline
from tests.fakes import FakeRouter, build_result, coder_result, testing_result

TOOLS = [("read_file", {"path": "a.py"}, "x"), ("write_file", {"path": "a.py", "content": "y"}, {"path": "a.py"}),
         ("run_pytest", {"path": "."}, {"passed": True, "summary": "3 passed"})]


def make_transport(polls_until_done: int):
    calls = {"send": 0, "get": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] == "message/send":
            calls["send"] += 1
            assert body["params"]["configuration"]["blocking"] is False
            result = build_result(TOOLS[:1], "", state="working")
            result["id"] = "task-1"
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})
        assert body["method"] == "tasks/get" and body["params"] == {"id": "task-1"}
        calls["get"] += 1
        done = calls["get"] >= polls_until_done
        result = build_result(TOOLS if done else TOOLS[:2], "done" if done else "", state="completed" if done else "working")
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    return httpx.MockTransport(handler), calls


async def test_send_task_live_polls_and_reports_each_tool_once():
    transport, calls = make_transport(polls_until_done=2)
    client = A2AClient("http://agent/", client=httpx.AsyncClient(transport=transport))
    seen: list[str] = []

    async def on_progress(e):
        seen.append(e["name"])

    result = await client.send_task_live("do it", on_progress, poll_interval=0)
    assert result["status"]["state"] == "completed"
    assert seen == ["read_file", "write_file", "run_pytest"]  # no duplicates across polls
    assert calls == {"send": 1, "get": 2}


async def test_send_task_live_times_out():
    transport, _ = make_transport(polls_until_done=10**6)
    client = A2AClient("http://agent/", client=httpx.AsyncClient(transport=transport))
    with pytest.raises(A2AError, match="still 'working'"):
        await client.send_task_live("do it", None, poll_interval=0, timeout=0)


def test_tool_line():
    assert _tool_line({"name": "write_file", "args": {"path": "sample-project/calc.py"}}) == "write_file sample-project/calc.py"
    assert _tool_line({"name": "run_pytest", "args": {"path": "p"}, "response": {"summary": "2 failed, 3 passed"}}) == "run_pytest p — 2 failed, 3 passed"
    assert _tool_line({"name": "git_commit", "args": {"message": "fix"}, "response": {"commit": "abc"}}) == "git_commit fix → abc"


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
    task = await orch.create(__import__("asdlc_orchestrator.models", fromlist=["TaskSpec"]).TaskSpec(goal="g", pipeline="code"))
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
