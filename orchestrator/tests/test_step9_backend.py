"""Step 9 backend: gate checks, cost summaries on one Langfuse layer, stats, evidence + diffstat, retry from an earlier
step, the cluster view, the audit log and its API."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from asdlc_orchestrator import cost, gates, k8s, stats
from asdlc_orchestrator.a2a import history_to_events, summarize
from asdlc_orchestrator.app import create_app
from asdlc_orchestrator.demo import build_demo_app
from asdlc_orchestrator.models import Attempt, Event, Task, TaskSpec, TaskState
from asdlc_orchestrator.service import Orchestrator
from asdlc_orchestrator.store import JsonFileRepository, MemoryRepository
from tests.conftest import make_pipeline
from tests.fakes import ADR, PLAN, SPEC, FakeRouter, artifact_result, build_result, coder_result, testing_result


# ---- gate checks ----------------------------------------------------------------------------------
def test_plan_gate_lists_structured_checks():
    ok = gates.plan_schema(history_to_events(artifact_result("plan")), "", {"artifact_path": "docs/plan.json", "project": "sample-project"})
    assert ok.passed and [c.name for c in ok.checks] == [
        "plan JSON found (written or echoed)", "plan matches the schema", "every task has a title", "every task has files_allowed",
        "every task has acceptance criteria", "≤ 3 tasks", "written to docs/plan.json"]
    assert all(c.passed for c in ok.checks)
    bad = dict(PLAN, tasks=[dict(PLAN["tasks"][0], acceptance_criteria=[])])
    res = gates.plan_schema(history_to_events(artifact_result("plan", artifact=bad)), "", {"artifact_path": "docs/plan.json"})
    assert not res.passed
    failed = [c for c in res.checks if not c.passed]
    assert failed and any("acceptance criteria" in c.name for c in failed) and res.reasons


def test_coder_and_testing_gates_expose_checks():
    res = gates.coder_scope(history_to_events(coder_result(writes=["sample-project/README.md"])), "",
                            {"project": "sample-project", "files_allowed": ["calc.py"]})
    assert not res.passed and [c.name for c in res.checks] == ["run_pytest was run", "run_pytest passed", "every write inside files_allowed"]
    assert res.checks[2].passed is False and "README.md" in (res.checks[2].detail or "")
    ok = gates.testing_verdict(history_to_events(testing_result()), testing_result()["history"][-1]["parts"][0]["text"])
    assert ok.passed and [c.name for c in ok.checks][-2:] == ["verdict JSON in the final answer", "verdict is pass"]


# ---- cost: one layer, per trace, attribution -------------------------------------------------------
def test_metrics_query_filters_to_our_layer():
    q = cost.metrics_query(datetime(2026, 8, 22, tzinfo=timezone.utc))
    assert q["filters"][0] == cost.LAYER_FILTER and q["view"] == "observations"


def _task(trace: str, attempts: list[tuple[str, str, int | None, int]], state: str = "completed", created: datetime | None = None) -> Task:
    t = Task(spec=TaskSpec(goal="g", pipeline="code"))
    t.trace_id = trace
    t.state = TaskState(state)
    if created:
        t.created_at = t.updated_at = created
    for n, (agent, step, item, tokens) in enumerate(attempts, start=1):
        t.attempts.append(Attempt(n=n, step=step, agent=agent, work_item=item, summary={"usage": {"input": tokens - 10, "output": 10, "total": tokens}}))
    return t


async def test_cost_summary_attributes_by_token_share_and_marks_retries(monkeypatch):
    monkeypatch.delenv("DEMO_COST", raising=False)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk"); monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk"); monkeypatch.setenv("LANGFUSE_BASE_URL", "http://lf")
    cost._cache.clear()
    calls: list[dict[str, Any]] = []

    async def fake_metrics(query: dict[str, Any]) -> list[dict[str, Any]]:
        calls.append(query)
        dims = [d["field"] for d in query.get("dimensions", [])]
        if dims == ["traceId"]:
            assert query["config"]["row_limit"] == 200 and query["orderBy"][0]["direction"] == "desc"
            return [{"traceId": "t1", "sum_totalCost": 1.0, "sum_totalTokens": 1000}]
        if dims == ["providedModelName"]:
            return [{"providedModelName": "gemini-2.5-flash", "sum_totalCost": 1.0, "sum_totalTokens": 1000}]
        if query.get("timeDimension"):
            return [{"time_dimension": "2026-08-22", "sum_totalCost": 1.0}]
        return [{"sum_totalCost": 1.0, "count_count": 4}]

    # coder first pass 600 tokens, testing 200, coder retry 200 → retries = 20 % of the trace's $1
    task = _task("t1", [("coder", "implement", None, 600), ("testing", "verify", None, 200), ("coder", "implement", None, 200)])
    out = await cost.summary([task], "7d", metrics=fake_metrics)
    assert out["source"] == "langfuse" and out["total"] == 1.0 and out["attributed"] == pytest.approx(1.0)
    assert out["retries_share"] == pytest.approx(0.2)
    by = {r["agent"]: r for r in out["by_agent"]}
    assert by["coder"]["first_pass"] == pytest.approx(0.6) and by["coder"]["retries"] == pytest.approx(0.2) and by["testing"]["total"] == pytest.approx(0.2)
    assert out["per_completed_strip"] == pytest.approx(1.0) and out["top_strips"][0]["task_id"] == task.id
    assert out["tokens"] == {"in": 970, "out": 30} and out["daily"][0]["day"] == "2026-08-22" and out["by_model"][0]["model"] == "gemini-2.5-flash"
    assert all(q["filters"][0] == cost.LAYER_FILTER for q in calls if q.get("view") == "observations")


async def test_cost_summary_unavailable_and_demo(monkeypatch):
    for k in ("DEMO_COST", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    assert (await cost.summary([], "today"))["source"] == "unavailable"
    monkeypatch.setenv("DEMO_COST", "0.04")
    task = _task("d1", [("coder", "implement", None, 1000)])
    out = await cost.summary([task], "today")
    assert out["source"] == "demo" and out["total"] == pytest.approx(1000 * cost.DEMO_PRICE_PER_TOKEN)
    strips, src = await cost.strips([task])
    assert src == "demo" and strips["d1"]["usd"] == pytest.approx(1000 * cost.DEMO_PRICE_PER_TOKEN)


# ---- stats -----------------------------------------------------------------------------------------
def test_stats_counts_and_gate_pass_rate():
    now = datetime(2026, 8, 22, 12, tzinfo=timezone.utc)
    t1 = _task("a", [("coder", "implement", None, 10)], state="running", created=now)
    t2 = _task("b", [("coder", "implement", None, 10)], state="completed", created=now)
    t3 = _task("c", [], state="escalated", created=now)
    t4 = _task("d", [], state="awaiting_approval", created=now)
    from asdlc_orchestrator.models import GateResult, Pending
    t2.attempts[0].gate = GateResult(name="coder_evidence", passed=True)
    t1.attempts[0].gate = GateResult(name="coder_evidence", passed=False)
    t4.pending = Pending(kind="tool", step="implement", attempt_n=1)
    out = stats.compute([t1, t2, t3, t4], now=now)
    assert out["in_flight"] == 1 and out["awaiting_you"] == 1 and out["tool_asks"] == 1 and out["escalated"] == 1
    assert out["done_today"] == 1 and out["gate_pass_rate"] == 0.5 and out["gated_attempts"] == 2 and out["strips"] == 4


# ---- evidence + diffstat -----------------------------------------------------------------------------
def test_summarize_collects_a_diffstat_from_write_file_responses():
    calls = [("write_file", {"path": "sample-project/calc.py", "content": "x"}, {"path": "sample-project/calc.py", "bytes": 1, "created": False, "lines_added": 18, "lines_removed": 2}),
             ("write_file", {"path": "sample-project/calc.py", "content": "y"}, {"path": "sample-project/calc.py", "bytes": 1, "created": False, "lines_added": 1, "lines_removed": 1}),
             ("run_pytest", {"path": "sample-project"}, {"passed": True, "summary": "5 passed", "output_tail": "..."})]
    s = summarize(history_to_events(build_result(calls, "done")))
    assert s["diffstat"] == {"sample-project/calc.py": [19, 3]}


async def test_attempt_records_pytest_evidence():
    router = FakeRouter(coder=[coder_result()], testing=[testing_result()])
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False), client_factory=router.client, retry_backoff=0.0)
    await orch.repo.init()
    task = await orch.run_task((await orch.create(TaskSpec(goal="g", pipeline="code"))).id)
    assert task.attempts[0].evidence["pytest"] == {"passed": True, "summary": "5 passed in 0.01s", "output_tail": ""}


# ---- retry from an earlier step -------------------------------------------------------------------
async def test_retry_from_an_earlier_step_rewinds_and_drops_later_artifacts():
    router = FakeRouter(pdm=[artifact_result("spec")], architect=[artifact_result("adr"), artifact_result("adr")],
                        techlead=[artifact_result("plan"), artifact_result("plan")],
                        coder=[coder_result(writes=["sample-project/README.md"])] * 4
                        + [coder_result(writes=["sample-project/calc.py", "sample-project/tests/test_power.py"]),
                           coder_result(writes=["sample-project/calc.py", "sample-project/tests/test_sqrt.py"])],
                        testing=[testing_result()] * 4)
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False), client_factory=router.client, retry_backoff=0.0)
    await orch.repo.init()
    from asdlc_orchestrator.models import FeatureRequest
    task = await orch.run_task((await orch.create(TaskSpec(request=FeatureRequest(title="Power", description="add power() to calc")))).id)
    assert task.state is TaskState.escalated and task.escalation["step"] == "implement"
    with pytest.raises(ValueError, match="unknown step"):
        await orch.decide(task.id, "retry", "x", from_step="nope")
    task = await orch.decide(task.id, "retry", "the ADR must list the test file", from_step="design")
    assert task.state is TaskState.running and task.cursor.step_index == 1 and task.cursor.work_item is None
    assert task.artifacts.spec is not None and task.artifacts.adr is None and task.artifacts.plan is None
    assert task.decisions[-1].from_step == "design" and task.loops == 0
    task = await orch.run_task(task.id)
    assert task.state is TaskState.completed and task.artifacts.plan is not None
    kinds = [e.kind for e in await orch.repo.list_events(limit=500)]
    assert "escalate" in kinds and "retry" in kinds and "filed" in kinds and "gate" in kinds and "done" in kinds


# ---- cluster view ------------------------------------------------------------------------------------
async def test_cluster_view_reads_agents_models_servers_and_deployments():
    async def fetch(path: str) -> dict[str, Any] | None:
        if path.endswith("/agents"):
            return {"items": [{"metadata": {"name": "coder"}, "spec": {"description": "Coder", "declarative": {"modelConfig": "gemini-vertex",
                     "tools": [{"type": "McpServer", "mcpServer": {"name": "toolserver", "toolNames": ["read_file", "git_commit"], "requireApproval": ["git_commit"]}}]}},
                     "status": {"conditions": [{"type": "Ready", "status": "True"}]}}]}
        if path.endswith("/modelconfigs"):
            return {"items": [{"metadata": {"name": "gemini-vertex"}, "spec": {"model": "gemini-2.5-flash", "provider": "GeminiVertexAI"}}]}
        if path.endswith("/mcpservers"):
            return {"items": [{"metadata": {"name": "toolserver"}, "spec": {"transportType": "http", "deployment": {"image": "asdlc/toolserver:dev"}},
                               "status": {"conditions": [{"type": "Programmed", "status": "True"}]}}]}
        if path.endswith("/deployments"):
            return {"items": [{"metadata": {"name": "coder"}, "status": {"readyReplicas": 1, "replicas": 1}}]}
        return None

    view = await k8s.cluster_view("kagent", fetch=fetch)
    assert view and view["agents"][0]["model_config"]["model"] == "gemini-2.5-flash"
    assert view["agents"][0]["tools"] == [{"name": "read_file", "server": "toolserver", "require_approval": False},
                                          {"name": "git_commit", "server": "toolserver", "require_approval": True}]
    assert view["agents"][0]["ready"] is True and view["agents"][0]["replicas"] == {"ready": 1, "wanted": 1}
    assert view["mcp_servers"][0]["ready"] is True and view["agents"][0]["harness"] == k8s.HARNESS
    assert await k8s.cluster_view("kagent", fetch=lambda p: (_ for _ in ()).throw(RuntimeError("boom"))) is None


# ---- audit -------------------------------------------------------------------------------------------
async def test_audit_store_filters_and_pages(tmp_path):
    repo = JsonFileRepository(tmp_path / "t.json")
    base = datetime(2026, 8, 22, 10, tzinfo=timezone.utc)
    for i, kind in enumerate(["filed", "gate", "pause", "approve", "tool"]):
        await repo.append_event(Event(at=base + timedelta(minutes=i), kind=kind, task_id="abc", actor="you" if kind == "approve" else "coder", text=f"{kind} happened"))
    rows = await repo.list_events(limit=2)
    assert [e.kind for e in rows] == ["tool", "approve"] and rows[0].id == 5
    assert [e.kind for e in await repo.list_events(before=rows[-1].id, limit=10)] == ["pause", "gate", "filed"]
    assert [e.kind for e in await repo.list_events(kinds=["gate", "pause"])] == ["pause", "gate"]
    assert [e.kind for e in await repo.list_events(q="you")] == ["approve"]
    assert [e.kind for e in await repo.list_events(since=base + timedelta(minutes=3))] == ["tool", "approve"]
    reloaded = JsonFileRepository(tmp_path / "t.json")  # persisted
    assert len(await reloaded.list_events(limit=100)) == 5


async def test_audit_and_stats_and_cost_endpoints():
    app = build_demo_app(delay=0, testing_fail_first=True, tool_approval=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            tid = (await c.post("/features?auto_approve=true", json={"title": "Add power and sqrt", "description": "power() and sqrt()", "source": "ui"})).json()["id"]
            for _ in range(400):
                await asyncio.sleep(0.01)
                if (await c.get(f"/tasks/{tid}")).json()["state"] not in ("queued", "running"):
                    break
            st = (await c.get("/stats")).json()
            assert st["done_today"] == 1 and st["gate_pass_rate"] is not None and st["strips"] == 1
            au = (await c.get("/audit?limit=3")).json()
            assert len(au["events"]) == 3 and au["next_before"] is not None and au["events"][0]["kind"] == "pr"  # step 11: done → memory → pr
            first = (await c.get("/audit?kinds=filed")).json()["events"]
            assert len(first) == 1 and first[0]["actor"] == "you" and "feature request from the ui" in first[0]["text"]
            assert (await c.get("/audit?q=testing_verdict%20failed")).json()["events"]
            ex = await c.get("/audit/export?kinds=gate")
            assert ex.status_code == 200 and "attachment" in ex.headers["content-disposition"] and all(e["kind"] == "gate" for e in ex.json())
            cs = (await c.get("/cost/summary?range=today")).json()
            assert cs["source"] == "demo" and cs["top_strips"][0]["task_id"] == tid and cs["by_agent"]
            strips = (await c.get("/cost/strips")).json()
            assert strips["source"] == "demo" and len(strips["strips"]) == 1
            ag = (await c.get("/agents")).json()
            assert ag["cluster"]["agents"] and ag["harness"] == k8s.HARNESS
            coder = next(a for a in ag["cluster"]["agents"] if a["name"] == "coder")
            assert {"name": "git_commit", "server": "toolserver", "require_approval": True} in coder["tools"]
            assert ag["tool_calls_today"]
            r = await c.post(f"/tasks/{tid}/decision", json={"decision": "retry", "from_step": "design"})
            assert r.status_code == 409  # completed, not escalated
