"""Step 8 — tool-approval gates: kagent pauses the agent before a gated tool; the orchestrator answers per policy
or hands the decision to the board; the reviewer's answer resumes the SAME agent run; pauses survive restarts."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from asdlc_orchestrator import hitl, policy
from asdlc_orchestrator.a2a import history_to_events, summarize
from asdlc_orchestrator.app import create_app
from asdlc_orchestrator.demo import build_demo_app
from asdlc_orchestrator.models import TaskSpec, TaskState, ToolRequest
from asdlc_orchestrator.registry import PipelineStep
from asdlc_orchestrator.service import Orchestrator
from asdlc_orchestrator.store import MemoryRepository
from tests.conftest import make_pipeline
from tests.fakes import FakeClient, FakeRouter, coder_result, paused_result, rejected_result, testing_result


# ---- protocol -----------------------------------------------------------------------------------
def test_paused_task_parsing_and_plumbing_is_not_tool_work():
    paused = paused_result(coder_result(), "git_commit")
    assert hitl.is_paused(paused)
    reqs = hitl.approval_requests(paused)
    assert [r.name for r in reqs] == ["git_commit"] and reqs[0].args["message"] == "fix" and reqs[0].confirmation_id == "conf-1"
    names = summarize(history_to_events(paused))["tools"]
    assert "adk_request_confirmation" not in names and "git_commit" not in names and "run_pytest" in names
    assert hitl.approval_requests(coder_result()) == []


def test_decision_message_shapes():
    msg = hitl.decision_message("task-1", "ctx-1", True)
    assert msg["taskId"] == "task-1" and msg["contextId"] == "ctx-1" and msg["role"] == "user"
    assert msg["parts"] == [{"kind": "data", "data": {"decision_type": "approve"}}]
    part = hitl.decision_part(False, "wrong commit message")
    assert part["data"] == {"decision_type": "reject", "rejection_reason": "wrong commit message"}
    assert hitl.args_digest({"a": 1, "b": 2}) == hitl.args_digest({"b": 2, "a": 1})


# ---- policy -------------------------------------------------------------------------------------
def test_policy_human_auto_scope():
    req = ToolRequest(name="git_commit", args={"message": "m", "path": "sample-project"})
    assert policy.decide_tool(PipelineStep(step="implement", agent="coder"), {}, req)[0] == "human"  # unlisted → human
    assert policy.decide_tool(PipelineStep(step="implement", agent="coder", tool_policy={"git_commit": "auto"}), {}, req)[0] == "auto"
    step = PipelineStep(step="implement", agent="coder", tool_policy={"write_file": "scope", "git_commit": "scope"})
    ctx = {"project": "sample-project", "files_allowed": ["calc.py", "tests/test_power.py"]}
    inside = ToolRequest(name="write_file", args={"path": "sample-project/calc.py", "content": "x"})
    outside = ToolRequest(name="write_file", args={"path": "sample-project/README.md", "content": "x"})
    assert policy.decide_tool(step, ctx, inside) == ("auto", "in scope: sample-project/calc.py")
    assert policy.decide_tool(step, ctx, outside)[0] == "human"
    assert policy.decide_tool(step, {"project": "p", "artifact_path": "docs/spec.json"}, ToolRequest(name="write_file", args={"path": "p/docs/spec.json"}))[0] == "auto"
    assert policy.decide_tool(step, ctx, req)[0] == "auto"  # scope on a non-write → auto


# ---- a fake kagent that pauses the Coder before git_commit --------------------------------------
class HitlRouter(FakeRouter):
    def __init__(self, reask: bool = False, **queues: list[Any]) -> None:
        super().__init__(**queues)
        self.reask = reask
        self.paused: dict[str, tuple[dict[str, Any], int]] = {}
        self.resumes: list[tuple[str, bool, str | None]] = []

    def client(self, url: str) -> "HitlClient":
        return HitlClient(self, url.rstrip("/").rsplit("/", 1)[-1])


class HitlClient(FakeClient):
    async def send_task_live(self, text: str, on_progress):
        result = await self.send_task(text)
        if self.agent != "coder":
            return result
        self.router.paused[result["id"]] = (result, 0)
        if on_progress:
            await on_progress({"type": "approval", "name": "git_commit", "args": {"message": "fix"}})
        return paused_result(result, "git_commit")

    async def resume_task_live(self, task_id: str, context_id: str | None, approve: bool, reason: str | None, on_progress):
        full, asks = self.router.paused.pop(task_id)
        self.router.resumes.append((task_id, approve, reason))
        if approve:
            return full
        if self.router.reask and asks == 0:  # the model insists once
            self.router.paused[task_id] = (full, 1)
            return paused_result(full, "git_commit", confirmation_id="conf-2")
        return rejected_result(full, "git_commit", reason)


def make_orch(router: HitlRouter, repo: MemoryRepository | None = None, git_commit: str = "human") -> Orchestrator:
    pipeline = make_pipeline(approval=False)
    for step in pipeline.pipelines["code"]:
        if step.step == "implement":
            step.tool_policy = {"git_commit": git_commit}
    return Orchestrator(repo or MemoryRepository(), pipeline, client_factory=router.client, retry_backoff=0.0)


async def start(orch: Orchestrator) -> Any:
    await orch.repo.init()
    task = await orch.create(TaskSpec(goal="g", pipeline="code"))
    return await orch.run_task(task.id)


async def test_pause_then_approve_resumes_the_same_attempt():
    router = HitlRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make_orch(router)
    task = await start(orch)
    assert task.state is TaskState.awaiting_approval
    p = task.pending
    assert p is not None and p.kind == "tool" and p.tool is not None and p.tool.name == "git_commit"
    assert p.a2a_task_id and p.context_id and p.attempt_n == 1 and p.writes_so_far == ["sample-project/calc.py"]
    assert task.attempts[0].finished_at is None and task.attempts[0].a2a_state == "input-required"
    statuses = [e["text"] for e in orch.hub.replay(0) if e["type"] == "status"]
    assert any("coder asks to git_commit fix — your decision (policy human)" in s for s in statuses)
    assert any("coder · asks to git_commit fix" in s for s in statuses)

    task = await orch.decide(task.id, "approve")
    assert task.state is TaskState.running and task.pending is not None and task.pending.resolution == "approve"
    task = await orch.run_task(task.id)
    assert task.state is TaskState.completed
    assert router.resumes == [(p.a2a_task_id, True, None)]
    assert len([a for a in task.attempts if a.step == "implement"]) == 1  # the same attempt, not a new one
    a = task.attempts[0]
    assert a.gate and a.gate.passed and a.summary["commits"] == ["abc1234"]
    assert [(d.decision, d.auto) for d in a.approvals] == [("approve", False)]
    assert task.decisions[0].kind == "tool" and task.decisions[0].tool == "git_commit"


async def test_reject_with_reason_resumes_and_the_agent_adapts():
    router = HitlRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make_orch(router)
    task = await start(orch)
    with pytest.raises(ValueError, match="reason"):
        await orch.decide(task.id, "changes")
    task = await orch.decide(task.id, "changes", "commit message must reference the work item")
    task = await orch.run_task(task.id)
    assert task.state is TaskState.completed
    assert router.resumes[0][1] is False and "work item" in (router.resumes[0][2] or "")
    a = task.attempts[0]
    assert "rejected by the reviewer" in (a.report or "") and a.summary["commits"] == []
    assert a.approvals[0].decision == "reject" and a.approvals[0].reason == "commit message must reference the work item"


async def test_repeated_ask_after_a_rejection_is_rejected_automatically():
    router = HitlRouter(reask=True, coder=[coder_result()], testing=[testing_result()])
    orch = make_orch(router)
    task = await start(orch)
    task = await orch.decide(task.id, "changes", "not yet")
    task = await orch.run_task(task.id)
    assert task.state is TaskState.completed
    assert [(d.decision, d.auto) for d in task.attempts[0].approvals] == [("reject", False), ("reject", True)]
    assert len(router.resumes) == 2 and router.resumes[1][1] is False


async def test_cancel_while_paused_ends_the_task_without_resuming():
    router = HitlRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make_orch(router)
    task = await start(orch)
    with pytest.raises(ValueError, match="retry"):
        await orch.decide(task.id, "retry")
    task = await orch.decide(task.id, "cancel")
    assert task.state is TaskState.cancelled and task.pending is None and router.resumes == []
    assert task.attempts[0].state is TaskState.failed and "cancelled by the reviewer" in (task.attempts[0].error or "")


async def test_auto_policy_answers_without_pausing():
    router = HitlRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make_orch(router, git_commit="auto")
    task = await start(orch)
    assert task.state is TaskState.completed and task.pending is None
    assert [(d.decision, d.auto, d.reason) for d in task.attempts[0].approvals] == [("approve", True, "policy auto")]
    assert router.resumes and router.resumes[0][1] is True


async def test_pause_survives_an_orchestrator_restart():
    repo = MemoryRepository()
    router = HitlRouter(coder=[coder_result()], testing=[testing_result()])
    task = await start(make_orch(router, repo))
    assert task.state is TaskState.awaiting_approval

    # restart while paused: nothing to resume, nothing failed
    orch2 = make_orch(router, repo)
    assert await orch2.recover() == []
    task = await orch2.repo.get(task.id)
    assert task.state is TaskState.awaiting_approval and task.pending and task.pending.kind == "tool"

    # restart between the decision and the resume: the open attempt is kept and resumed, not failed
    await orch2.decide(task.id, "approve")
    orch3 = make_orch(router, repo)
    assert await orch3.recover() == [task.id]
    task = await orch3.repo.get(task.id)
    assert task.attempts[0].error is None and task.pending and task.pending.resolution == "approve"
    task = await orch3.run_task(task.id)
    assert task.state is TaskState.completed and task.attempts[0].gate.passed


async def test_api_decisions_on_a_tool_pending():
    router = HitlRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make_orch(router)
    app = create_app(orch)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            tid = (await c.post("/tasks", json={"goal": "g", "pipeline": "code"})).json()["id"]
            for _ in range(200):
                await asyncio.sleep(0.01)
                task = (await c.get(f"/tasks/{tid}")).json()
                if task["state"] == "awaiting_approval":
                    break
            assert task["pending"]["kind"] == "tool" and task["pending"]["tool"]["name"] == "git_commit"
            assert (await c.post(f"/tasks/{tid}/decision", json={"decision": "retry"})).status_code == 409
            assert (await c.post(f"/tasks/{tid}/decision", json={"decision": "changes"})).status_code == 409  # reason required
            r = await c.post(f"/tasks/{tid}/decision", json={"decision": "approve"})
            assert r.status_code == 200 and r.json()["state"] == "running"
            for _ in range(200):
                await asyncio.sleep(0.01)
                task = (await c.get(f"/tasks/{tid}")).json()
                if task["state"] not in ("queued", "running"):
                    break
            assert task["state"] == "completed" and task["decisions"][0]["kind"] == "tool"


async def test_demo_backend_pauses_the_coder_before_the_commit():
    app = build_demo_app(delay=0, testing_fail_first=False, tool_approval=True)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            tid = (await c.post("/tasks", json={"goal": "demo", "pipeline": "code"})).json()["id"]
            for _ in range(300):
                await asyncio.sleep(0.01)
                task = (await c.get(f"/tasks/{tid}")).json()
                if task["state"] == "awaiting_approval":
                    break
            assert task["pending"]["kind"] == "tool" and task["pending"]["tool"]["args"]["message"] == "fix"
            await c.post(f"/tasks/{tid}/decision", json={"decision": "approve"})
            for _ in range(300):
                await asyncio.sleep(0.01)
                task = (await c.get(f"/tasks/{tid}")).json()
                if task["state"] not in ("queued", "running"):
                    break
            assert task["state"] == "completed"
            assert app.state.demo_router.resumes[0][1] is True


class FlakyRouter(HitlRouter):
    """The agent pod is restarting: the first `failures` resumes are refused."""

    def __init__(self, failures: int, **queues: Any) -> None:
        super().__init__(**queues)
        self.failures = failures
        self.attempted = 0

    def client(self, url: str) -> "FlakyClient":
        return FlakyClient(self, url.rstrip("/").rsplit("/", 1)[-1])


class FlakyClient(HitlClient):
    async def resume_task_live(self, task_id: str, context_id: str | None, approve: bool, reason: str | None, on_progress):
        self.router.attempted += 1
        if self.router.attempted <= self.router.failures:
            raise httpx.ConnectError("connection refused")
        return await super().resume_task_live(task_id, context_id, approve, reason, on_progress)


async def test_resume_retries_while_the_agent_pod_restarts():
    router = FlakyRouter(2, coder=[coder_result()], testing=[testing_result()])
    orch = make_orch(router)
    task = await start(orch)
    await orch.decide(task.id, "approve")
    task = await orch.run_task(task.id)
    assert task.state is TaskState.completed and router.attempted == 3 and len(router.resumes) == 1


async def test_unreachable_agent_restores_the_pause_instead_of_failing():
    router = FlakyRouter(100, coder=[coder_result()], testing=[testing_result()])
    orch = make_orch(router)
    task = await start(orch)
    await orch.decide(task.id, "approve")
    task = await orch.run_task(task.id)
    assert task.state is TaskState.awaiting_approval
    assert task.pending and task.pending.kind == "tool" and task.pending.resolution is None
    a = task.attempts[0]
    assert a.state is TaskState.running and a.error is None and a.finished_at is None and a.approvals == []
    assert any("could not be reached" in e["text"] for e in orch.hub.replay(0) if e["type"] == "status")
    # the pod is back: deciding again resumes and finishes
    router.failures = 0
    await orch.decide(task.id, "approve")
    task = await orch.run_task(task.id)
    assert task.state is TaskState.completed and [d.decision for d in task.attempts[0].approvals] == ["approve"]
