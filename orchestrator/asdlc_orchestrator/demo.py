"""Demo backend for the live UI and its browser tests: the REAL orchestrator engine, API,
SSE and HITL — but the agents are canned results replayed with small delays, so the
board animates deterministically without a cluster, a model or a cent.

    uv run python -m asdlc_orchestrator.demo            # :8080
    DEMO_DELAY=0.3 DEMO_TESTING_FAIL_FIRST=1 SSE_DROP_EVERY=10 uv run python -m asdlc_orchestrator.demo

Env: DEMO_DELAY (seconds per tool call, default 1.0), DEMO_TESTING_FAIL_FIRST (the first verify
of each task fails once → shows the holding pattern), DEMO_TOOL_APPROVAL (default 1: the Coder pauses
before git_commit like kagent does with requireApproval → the Clearance rail's tool mode),
SSE_DROP_EVERY (close every SSE stream after N events → exercises the client's reconnect),
DEMO_COST (cost ticker value, default 0.0421).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from typing import Any, Awaitable, Callable

import uvicorn

from . import tracing
from .a2a import history_to_events
from .canned import artifact_result, coder_result, paused_result, rejected_result, split_at_tool, testing_result
from .app import create_app
from .registry import Pipeline, load_pipeline
from .service import Orchestrator
from .store import MemoryRepository
from .workspace import FakeWorkspace

Progress = Callable[[dict[str, Any]], Awaitable[None]]


class DemoRouter:
    """Hands out canned results per agent; the first `verify` of each task can fail once."""

    def __init__(self, delay: float, testing_fail_first: bool, tool_approval: bool = True) -> None:
        self.delay = delay
        self.testing_fail_first = testing_fail_first
        self.tool_approval = tool_approval
        self.seen_verify: dict[str, int] = {}
        self.calls: list[tuple[str, str]] = []
        self.paused: dict[str, dict[str, Any]] = {}  # a2a task id → the full canned run, waiting for the reviewer
        self.resumes: list[tuple[str, bool, str | None]] = []

    def client(self, url: str) -> "DemoClient":
        return DemoClient(self, url.rstrip("/").rsplit("/", 1)[-1])

    def result_for(self, agent: str, text: str) -> dict[str, Any]:
        # step 11: the canned results name `sample-project/…`; the task's project directory is its clone (tasks/<id>)
        m = re.search(r"Project directory: (\S+)", text)
        project = m.group(1) if m else "sample-project"
        result = self._result_for(agent, text)
        if project != "sample-project":
            result = json.loads(json.dumps(result).replace('"sample-project/', f'"{project}/').replace('"sample-project"', f'"{project}"'))
        return result

    def _result_for(self, agent: str, text: str) -> dict[str, Any]:
        if agent == "pdm":
            return artifact_result("spec")
        if agent == "architect":
            return artifact_result("adr")
        if agent == "techlead":
            return artifact_result("plan")
        if agent == "coder":
            m = re.search(r"Work item (\w+):", text)  # the implement prompt names exactly one work item
            if m is None:  # a plain `code` goal: calc.py only (coder_evidence forbids test edits there)
                return coder_result()
            allowed = re.search(r"Files you may write \(and nothing else\): ([^\n]+)", text)
            if allowed:  # the canned Coder writes exactly what the work item allows (evaluation items vary)
                files = [f.strip() for f in allowed.group(1).split(",") if f.strip()]
                return coder_result(writes=[f if f.startswith("sample-project/") else f"sample-project/{f}" for f in files])
            item = "tests/test_sqrt.py" if m.group(1) == "T2" else "tests/test_power.py"
            return coder_result(writes=["sample-project/calc.py", f"sample-project/{item}"])
        if agent == "testing":
            key = text[:200]
            n = self.seen_verify.get(key, 0)
            self.seen_verify[key] = n + 1
            if self.testing_fail_first and n == 0 and "Work item" in text:
                return testing_result(pytest_passed=False, verdict="fail", feedback="sqrt(-1) must raise ValueError, not return nan")
            return testing_result()
        return testing_result()


class DemoClient:
    def __init__(self, router: DemoRouter, agent: str) -> None:
        self.router, self.agent = router, agent

    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]:
        return await self.send_task_live(text, None)

    async def send_task_live(self, text: str, on_progress: Progress | None) -> dict[str, Any]:
        self.router.calls.append((self.agent, text))
        result = self.router.result_for(self.agent, text)
        if self.agent == "coder" and self.router.tool_approval:
            # like kagent with requireApproval [git_commit]: the run pauses before the commit
            head, _, call = split_at_tool(result, "git_commit")
            await self._play(history_to_events({"history": head}), on_progress)
            if on_progress:
                await on_progress({"type": "approval", "name": call["name"], "args": call.get("args") or {}})
            self.router.paused[result["id"]] = result
            return paused_result(result, "git_commit")
        await self._play(history_to_events(result), on_progress)
        await asyncio.sleep(self.router.delay)
        return result

    async def resume_task_live(self, task_id: str, context_id: str | None, approve: bool, reason: str | None,
                               on_progress: Progress | None) -> dict[str, Any]:
        full = self.router.paused.pop(task_id)
        self.router.resumes.append((task_id, approve, reason))
        if approve:
            _, tail, _ = split_at_tool(full, "git_commit")
            await self._play(history_to_events({"history": tail}), on_progress)
            await asyncio.sleep(self.router.delay)
            return full
        await asyncio.sleep(self.router.delay)
        return rejected_result(full, "git_commit", reason)

    async def resume_task(self, task_id: str, context_id: str | None, approve: bool, reason: str | None = None) -> dict[str, Any]:
        return await self.resume_task_live(task_id, context_id, approve, reason, None)

    async def _play(self, events: list[dict[str, Any]], on_progress: Progress | None) -> None:
        for e in events:
            if e["type"] == "tool":
                await asyncio.sleep(self.router.delay)
                if on_progress:
                    await on_progress(e)


def build_demo_app(delay: float | None = None, testing_fail_first: bool | None = None, pipeline: Pipeline | None = None,
                   tool_approval: bool | None = None):
    delay = float(os.environ.get("DEMO_DELAY", "1.0")) if delay is None else delay
    fail_first = (os.environ.get("DEMO_TESTING_FAIL_FIRST", "1") == "1") if testing_fail_first is None else testing_fail_first
    tool_approval = (os.environ.get("DEMO_TOOL_APPROVAL", "1") == "1") if tool_approval is None else tool_approval
    os.environ.setdefault("DEMO_COST", "0.0421")
    os.environ.setdefault("DEMO_CLUSTER", "1")
    os.environ.setdefault("LANGFUSE_PUBLIC_URL", "http://langfuse.example/")
    if not tracing.configured():  # no Langfuse in the demo: still mint trace ids so "View trace" links render
        tracing.current_trace_id = lambda: uuid.uuid4().hex  # type: ignore[assignment]
    router = DemoRouter(delay, fail_first, tool_approval)
    workspace = FakeWorkspace()  # step 11: per-task clones, pushes and PRs are recorded in memory (links render, nothing leaves the host)
    orch = Orchestrator(MemoryRepository(), pipeline or load_pipeline(), client_factory=router.client, retry_backoff=0.0, workspace=workspace)
    app = create_app(orch)
    app.state.demo_router = router
    app.state.demo_workspace = workspace
    return app


def main() -> None:
    uvicorn.run(build_demo_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8080")), log_level="info")


if __name__ == "__main__":
    main()
