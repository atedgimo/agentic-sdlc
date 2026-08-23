"""Step 10: the evaluation harness — one declared step on given inputs, unattended, the record carries the evidence."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from asdlc_orchestrator.app import create_app
from asdlc_orchestrator.models import Artifacts, EvalSpec, FeatureRequest, TaskSpec, TaskState
from asdlc_orchestrator.service import Orchestrator
from asdlc_orchestrator.store import MemoryRepository
from tests.conftest import make_pipeline
from tests.fakes import ADR, PLAN, SPEC, FakeRouter, artifact_result, coder_result, testing_result
from tests.test_hitl_tools import HitlRouter


def make(router, **kw) -> Orchestrator:
    return Orchestrator(MemoryRepository(), make_pipeline(approval=True), client_factory=router.client, retry_backoff=0.0, **kw)


async def test_pdm_item_runs_the_spec_step_with_the_real_prompt_and_gate():
    router = FakeRouter(pdm=[artifact_result("spec")])
    orch = make(router)
    await orch.repo.init()
    spec = TaskSpec(request=FeatureRequest(title="Add power", description="power(base, exponent) for the calculator"),
                    eval=EvalSpec(step="spec", dataset="pdm", item="pdm-power", run="r1"))
    assert spec.pipeline == "eval" and spec.auto_approve and spec.unattended
    task = await orch.run_task((await orch.create(spec)).id)
    assert task.state is TaskState.completed and task.max_loops == 0
    assert [a.step for a in task.attempts] == ["spec"] and task.attempts[0].gate and task.attempts[0].gate.passed
    assert task.attempts[0].artifact and task.artifacts.spec and [c.name for c in task.attempts[0].gate.checks]
    assert "Add power" in router.calls[0][1]  # the PDM prompt carried the request
    events = [e.kind for e in await orch.repo.list_events(limit=50)]
    assert "filed" in events and "pause" not in events


async def test_design_and_plan_items_read_seeded_artifacts():
    router = FakeRouter(architect=[artifact_result("adr")], techlead=[artifact_result("plan")])
    orch = make(router)
    await orch.repo.init()
    t = await orch.run_task((await orch.create(TaskSpec(goal="g", eval=EvalSpec(step="design", artifacts=Artifacts(spec=SPEC))))).id)
    assert t.state is TaskState.completed and t.artifacts.adr and "Add power and sqrt" in router.calls[0][1]
    t = await orch.run_task((await orch.create(TaskSpec(goal="g", eval=EvalSpec(step="plan", artifacts=Artifacts(spec=SPEC, adr=ADR))))).id)
    assert t.state is TaskState.completed and t.artifacts.plan and "math module" in router.calls[1][1]


async def test_coder_item_uses_the_work_item_scope_and_auto_approves_the_commit():
    router = HitlRouter(coder=[coder_result(writes=["sample-project/calc.py", "sample-project/tests/test_power.py"])])
    orch = make(router)
    await orch.repo.init()
    spec = TaskSpec(goal="g", eval=EvalSpec(step="implement", artifacts=Artifacts(plan=PLAN), work_item=0))
    task = await orch.run_task((await orch.create(spec)).id)
    assert task.state is TaskState.completed  # never paused on git_commit
    a = task.attempts[0]
    assert a.gate and a.gate.name == "coder_scope" and a.gate.passed
    assert [(d.decision, d.auto, d.reason) for d in a.approvals] == [("approve", True, "unattended run")]
    assert "T1" in router.calls[0][1] and a.summary["commits"] == ["abc1234"]


async def test_coder_item_without_a_plan_gets_a_one_item_plan_from_files_allowed():
    router = FakeRouter(coder=[coder_result(writes=["sample-project/README.md"])])
    orch = make(router)
    await orch.repo.init()
    spec = TaskSpec(goal="Document the calculator", eval=EvalSpec(step="implement", files_allowed=["calc.py"]))
    task = await orch.run_task((await orch.create(spec)).id)
    assert task.state is TaskState.failed  # gate failed, no loop in eval runs
    assert task.attempts[0].gate and not task.attempts[0].gate.passed and "README.md" in task.attempts[0].gate.reasons[0]
    assert task.artifacts.plan["tasks"][0]["files_allowed"] == ["calc.py"]


async def test_testing_item_records_the_verdict():
    router = FakeRouter(testing=[testing_result(pytest_passed=False, verdict="fail", feedback="fix sqrt")])
    orch = make(router)
    await orch.repo.init()
    task = await orch.run_task((await orch.create(TaskSpec(goal="g", eval=EvalSpec(step="verify", artifacts=Artifacts(plan=PLAN), work_item=0)))).id)
    assert task.state is TaskState.failed and task.attempts[0].verdict["verdict"] == "fail"
    assert task.attempts[0].evidence["pytest"]["passed"] is False


async def test_unknown_step_is_rejected_and_runs_are_listable():
    router = FakeRouter(pdm=[artifact_result("spec")])
    orch = make(router)
    app = create_app(orch)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/tasks", json={"goal": "g", "eval": {"step": "nope"}})
            assert r.status_code == 422
            r = await c.post("/tasks", json={"request": {"title": "Add power", "description": "power() for the calculator"},
                                             "eval": {"step": "spec", "dataset": "pdm", "item": "i1", "run": "r-42"}})
            assert r.status_code == 202
            for _ in range(200):
                await asyncio.sleep(0.01)
                if (await c.get(f"/tasks/{r.json()['id']}")).json()["state"] not in ("queued", "running"):
                    break
            assert [t["spec"]["eval"]["item"] for t in (await c.get("/tasks?run=r-42")).json()] == ["i1"]
            assert (await c.get("/tasks?run=other")).json() == []
