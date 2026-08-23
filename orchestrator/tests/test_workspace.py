"""Step 11 — the git-backed workspace and the project memory, driven through a FakeWorkspace:
one clone per task, push only after a passed gate, rollback after a failed one, a draft PR on completion,
evaluation runs local-only, notes written from what happened and injected into the next prompts."""

from __future__ import annotations

import asyncio

import httpx

from asdlc_orchestrator import prompts
from asdlc_orchestrator.app import create_app
from asdlc_orchestrator.memory import ProjectNote, notes_block
from asdlc_orchestrator.models import Artifacts, EvalSpec, FeatureRequest, Task, TaskSpec, TaskState
from asdlc_orchestrator.service import Orchestrator
from asdlc_orchestrator.store import JsonFileRepository, MemoryRepository
from asdlc_orchestrator.workspace import FakeWorkspace, WorkspaceClient, WorkspaceError, clone_relative
from tests.conftest import make_pipeline
from tests.fakes import ADR, PLAN, SPEC, FakeRouter, artifact_result, coder_result, testing_result


def make(router, ws: FakeWorkspace | None = None, approval: bool = False, repo=None, **kw) -> Orchestrator:
    return Orchestrator(repo or MemoryRepository(), make_pipeline(approval=approval), client_factory=router.client, retry_backoff=0.0,
                        workspace=ws if ws is not None else FakeWorkspace(), **kw)


def ops(ws: FakeWorkspace, task_id: str | None = None) -> list[str]:
    return [op for op, tid, _ in ws.calls if task_id is None or tid == task_id]


async def test_code_task_clones_pushes_accepted_work_and_opens_a_draft_pr():
    ws = FakeWorkspace()
    router = FakeRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make(router, ws)
    task = await orch.create(TaskSpec(goal="make the tests pass"))
    assert task.workspace == f"tasks/{task.id}" and task.branch == f"asdlc/{task.id}" and task.repo == "example/asdlc-sample-calc"
    assert task.workspace_head and task.branch_url.endswith(task.branch) and ops(ws) == ["create"]
    head0 = task.workspace_head
    # the prompts point the agents at the clone, not at the shared project directory
    done = await orch.run_task(task.id)
    assert f"Project directory: tasks/{task.id}" in router.calls[0][1] and "git clone of example/asdlc-sample-calc" in router.calls[0][1]
    assert f'git_diff` with path="tasks/{task.id}"' in router.calls[1][1] and f'base="{head0}"' in router.calls[1][1]
    assert done.state is TaskState.completed
    assert ops(ws) == ["create", "accept", "accept", "pr"]
    accepts = [a for op, _, a in ws.calls if op == "accept"]
    assert accepts[0]["push"] is True and accepts[0]["message"].startswith("asdlc: implement accepted (attempt 1, gate coder_evidence)")
    assert done.workspace_head == ws.heads[task.id] != head0 and ws.pushed[task.branch] == done.workspace_head
    assert done.pr_url == "https://github.com/example/asdlc-sample-calc/pull/1" and done.pr_number == 1
    title, body = ws.calls[-1][2]["title"], ws.calls[-1][2]["body"]
    assert title == "make the tests pass" and "| 1 | implement | coder | coder_evidence | passed |" in body and "2 attempt(s)" in body
    kinds = [e.kind for e in await orch.repo.list_events(limit=50)]
    assert kinds.count("workspace") == 2 and "pr" in kinds
    pr_event = next(e for e in await orch.repo.list_events(kinds=["pr"]))
    assert "draft pull request #1 opened" in pr_event.text and pr_event.data["url"] == done.pr_url
    assert (await orch.repo.get(task.id)).pr_url == done.pr_url  # persisted


async def test_failed_gate_rolls_the_clone_back_to_the_accepted_commit():
    ws = FakeWorkspace()
    # attempt 1: the Coder writes a test file (forbidden by coder_evidence) and commits → gate fails → rollback;
    # attempt 2 passes → accept; Testing passes → accept → PR
    router = FakeRouter(coder=[coder_result(touch_tests=True), coder_result()], testing=[testing_result()])
    orch = make(router, ws)
    task = await orch.create(TaskSpec(goal="g"))
    head0 = task.workspace_head
    done = await orch.run_task(task.id)
    assert done.state is TaskState.completed and done.loops == 1
    assert ops(ws) == ["create", "reset", "accept", "accept", "pr"]
    reset = next(a for op, _, a in ws.calls if op == "reset")
    assert reset["to"] == head0  # back to the state BEFORE the rejected attempt
    assert len(done.rollbacks) == 1 and done.rollbacks[0]["attempt_n"] == 1 and done.rollbacks[0]["to"] == head0
    assert done.rollbacks[0]["writes"] == ["sample-project/tests/test_calc.py"] and done.rollbacks[0]["commits"] == ["abc1234"]
    assert ws.pushed[task.branch] == done.workspace_head and done.workspace_head != head0
    ev = next(e for e in await orch.repo.list_events(kinds=["workspace"]) if e.data.get("op") == "reset")
    assert "rolled back attempt 1 (implement)" in ev.text and "1 file(s) and 1 commit(s) discarded" in ev.text
    # the verify prompt names the accepted base the Coder built on
    assert f'base="{head0}"' in router.calls[2][1]
    assert "rolled back before this branch was pushed" in ws.calls[-1][2]["body"]


async def test_testing_rejection_does_not_reset_and_the_coder_builds_on_its_accepted_commit():
    ws = FakeWorkspace()
    router = FakeRouter(coder=[coder_result(), coder_result()], testing=[testing_result(verdict="fail", feedback="sqrt is wrong"), testing_result()])
    orch = make(router, ws)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.completed
    assert ops(ws) == ["create", "accept", "accept", "accept", "pr"]  # no reset: the Testing attempt wrote nothing
    assert done.rollbacks == []


async def test_evaluation_tasks_stay_local_and_open_no_pr():
    ws = FakeWorkspace()
    router = FakeRouter()
    orch = make(router, ws)
    setup = {"sample-project/calc.py": "def add(a, b):\n    return a + b\n", "tests/test_calc.py": "import calc\n"}
    spec = TaskSpec(goal="g", setup=setup, eval=EvalSpec(step="implement", artifacts=Artifacts(plan=PLAN), work_item=0))
    assert spec.git == "local" and spec.memory is False
    task = await orch.create(spec)
    router.queues["coder"] = [coder_result(writes=[f"tasks/{task.id}/calc.py", f"tasks/{task.id}/tests/test_power.py"])]
    assert ops(ws) == ["create", "apply"]
    applied = ws.calls[1][2]["files"]
    assert applied == {"calc.py": "def add(a, b):\n    return a + b\n", "tests/test_calc.py": "import calc\n"}  # legacy prefix stripped
    done = await orch.run_task(task.id)
    assert done.state is TaskState.completed and ops(ws) == ["create", "apply", "accept"]
    assert ws.calls[-1][2]["push"] is False and done.pr_url is None and ws.pushed == {}
    assert done.branch_url and done.workspace_head == ws.heads[task.id]


async def test_workspace_trouble_never_leaves_an_unknown_tree():
    # create refused → the API answers 502 and no task exists
    ws = FakeWorkspace(fail={"create"})
    orch = make(FakeRouter(), ws)
    app = create_app(orch)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/tasks", json={"goal": "g"})
            assert r.status_code == 502 and "workspace" in r.json()["detail"]
            assert (await c.get("/tasks")).json() == []
    # accept refused → the attempt fails (the work is not silently left behind), the task is failed
    ws = FakeWorkspace(fail={"accept"})
    router = FakeRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make(router, ws)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.failed and "workspace accept failed after implement" in done.attempts[0].error
    assert len(router.calls) == 1
    # reset refused → same
    ws = FakeWorkspace(fail={"reset"})
    router = FakeRouter(coder=[coder_result(touch_tests=True), coder_result()], testing=[testing_result()])
    orch = make(router, ws)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.failed and "workspace reset failed" in done.attempts[0].error
    # a PR refusal keeps the task completed (the branch is pushed)
    ws = FakeWorkspace(fail={"pr"})
    router = FakeRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make(router, ws)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.completed and done.pr_url is None
    assert "pull request not opened" in next(e.text for e in await orch.repo.list_events(kinds=["pr"]))


async def test_without_a_workspace_api_the_shared_directory_behaviour_is_unchanged(make_orchestrator):
    router = FakeRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make_orchestrator(router)  # NullWorkspace
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.completed and done.workspace is None and done.pr_url is None
    assert "Project directory: sample-project" in router.calls[0][1] and "git_diff" not in router.calls[1][1]
    assert done.project_dir() == "sample-project"


async def test_feature_pipeline_pushes_each_accepted_step_and_the_pr_carries_the_spec_and_items():
    ws = FakeWorkspace()
    router = FakeRouter(pdm=[artifact_result("spec")], architect=[artifact_result("adr")], techlead=[artifact_result("plan")],
                        testing=[testing_result(), testing_result()])
    orch = make(router, ws)
    task = await orch.create(TaskSpec(request=FeatureRequest(title="Add power and sqrt", description="power(base, exponent) and sqrt(x) for the calculator"),
                                      auto_approve=True, unattended=True))
    # the Coder writes inside the task's clone — a write to the old shared directory would be out of scope now
    router.queues["coder"] = [coder_result(writes=[f"tasks/{task.id}/calc.py", f"tasks/{task.id}/tests/test_power.py"]),
                              coder_result(writes=[f"tasks/{task.id}/calc.py", f"tasks/{task.id}/tests/test_sqrt.py"])]
    done = await orch.run_task(task.id)
    assert done.state is TaskState.completed
    assert ops(ws) == ["create"] + ["accept"] * 7 + ["pr"]  # spec, design, plan, implement×2, verify×2
    messages = [a["message"] for op, _, a in ws.calls if op == "accept"]
    assert messages[0].startswith("asdlc: spec accepted") and messages[3].startswith("asdlc: implement item 1 accepted") and messages[6].startswith("asdlc: verify item 2 accepted")
    title, body = ws.calls[-1][2]["title"], ws.calls[-1][2]["body"]
    assert title == SPEC["title"] and "### Work items" in body and "**T1**" in body and "### Acceptance criteria" in body and "### Decision" in body
    # the gate context judges scope with the clone as the prefix
    assert done.attempts[3].gate.passed and done.attempts[3].gate.name == "coder_scope"
    # …and a write outside the clone (the old shared directory) is a scope violation
    ws2, router2 = FakeWorkspace(), FakeRouter(pdm=[artifact_result("spec")], architect=[artifact_result("adr")], techlead=[artifact_result("plan")])
    orch2 = make(router2, ws2)
    t2 = await orch2.create(TaskSpec(request=FeatureRequest(title="Add power and sqrt", description="power(base, exponent) and sqrt(x)"),
                                     auto_approve=True, unattended=True, max_loops=0))
    router2.queues["coder"] = [coder_result(writes=["sample-project/calc.py", "sample-project/tests/test_power.py"])]
    t2 = await orch2.run_task(t2.id)
    assert t2.state is TaskState.escalated and "outside the task's allowed scope" in t2.attempts[3].gate.reasons[0]
    assert ops(ws2)[-1] == "reset"  # and it was rolled back


async def test_project_memory_is_written_from_what_happened_and_injected_into_later_prompts():
    ws = FakeWorkspace()
    repo = MemoryRepository()
    # feature 1: the human sends the plan back with a note; the ADR is accepted; the feature completes
    router = FakeRouter(pdm=[artifact_result("spec")], architect=[artifact_result("adr")], techlead=[artifact_result("plan"), artifact_result("plan")],
                        testing=[testing_result(), testing_result()])
    orch = make(router, ws, approval=True, repo=repo)
    task = await orch.create(TaskSpec(request=FeatureRequest(title="Add power and sqrt", description="power(base, exponent) and sqrt(x) for the calculator")))
    d = f"tasks/{task.id}"
    router.queues["coder"] = [coder_result(writes=[f"{d}/calc.py", f"{d}/tests/test_calc.py"]),  # out of scope → rejected, rolled back
                              coder_result(writes=[f"{d}/calc.py", f"{d}/tests/test_power.py"]), coder_result(writes=[f"{d}/calc.py", f"{d}/tests/test_sqrt.py"])]
    t = await orch.run_task(task.id)  # pauses after spec
    assert t.state is TaskState.awaiting_approval and t.pending.step == "spec"
    await orch.decide(task.id, "approve")
    t = await orch.run_task(task.id)  # pauses after design
    assert t.pending.step == "design"
    await orch.decide(task.id, "approve")
    t = await orch.run_task(task.id)  # pauses after plan
    assert t.pending.step == "plan"
    await orch.decide(task.id, "changes", "keep sqrt in calc.py, do not add a module")
    t = await orch.run_task(task.id)  # plan re-run → pause again
    await orch.decide(task.id, "approve")
    t = await orch.run_task(task.id)  # implement: attempt 1 fails the scope gate (rollback), attempt 2 passes → pause
    assert t.state is TaskState.awaiting_approval and t.pending.step == "implement"
    notes = await repo.list_notes("sample-project")
    kinds = {n.kind: n.note for n in notes}
    assert kinds["reviewer"] == "plan: keep sqrt in calc.py, do not add a module"
    assert kinds["convention"].startswith("ADR Implement power and sqrt in calc.py: ") and "files: calc.py" in kinds["convention"]
    assert kinds["pitfall"].startswith("implement: ") and "tests/test_calc.py" in kinds["pitfall"]
    # the implement prompt of attempt 2 already carried the reviewer's and the ADR's notes
    implement_prompts = [text for agent, text in router.calls if agent == "coder"]
    assert "Project notes (learned on this repository" in implement_prompts[1] and "[reviewer] plan: keep sqrt in calc.py" in implement_prompts[1]
    # finish: approve implement, verify → completed → a history note
    for _ in range(6):
        t = await orch.repo.get(task.id)
        if t.state is TaskState.completed:
            break
        if t.state is TaskState.awaiting_approval:
            await orch.decide(task.id, "approve")
        await orch.run_task(task.id)
    t = await orch.repo.get(task.id)
    assert t.state is TaskState.completed
    history = [n for n in await repo.list_notes("sample-project") if n.kind == "history"]
    assert len(history) == 1 and history[0].note.startswith("Add power and sqrt: power(base")
    memory_events = [e for e in await orch.repo.list_events(kinds=["memory"], limit=50)]
    assert len(memory_events) == 4 and all(e.text.startswith("noted [") for e in memory_events)

    # feature 2 on the same project sees every note, newest first; an evaluation task sees none
    router2 = FakeRouter(pdm=[artifact_result("spec")], coder=[coder_result()])
    orch2 = make(router2, FakeWorkspace(), repo=repo)
    await orch2.run_task((await orch2.create(TaskSpec(request=FeatureRequest(title="Add modulo", description="modulo(a, b) for the calculator"),
                                                       auto_approve=True, unattended=True))).id)
    pdm_prompt = router2.calls[0][1]
    assert "Project notes" in pdm_prompt and "[history] Add power and sqrt" in pdm_prompt and "[pitfall] implement:" in pdm_prompt
    assert pdm_prompt.index("[history]") < pdm_prompt.index("[reviewer]")  # newest first
    await orch2.run_task((await orch2.create(TaskSpec(goal="g", eval=EvalSpec(step="implement", artifacts=Artifacts(plan=PLAN), work_item=0)))).id)
    assert "Project notes" not in router2.calls[-1][1]
    # duplicates collapse, the cap retires the oldest
    n1 = await repo.add_note(ProjectNote(project="sample-project", kind="manual", note="use 4-space indents"))
    n2 = await repo.add_note(ProjectNote(project="sample-project", kind="manual", note="use 4-space indents"))
    assert n1.id == n2.id
    for i in range(60):
        await repo.add_note(ProjectNote(project="other", kind="manual", note=f"note {i}"))
    assert len(await repo.list_notes("other")) == 50 and (await repo.list_notes("other"))[0].note == "note 59"
    assert await repo.deactivate_note(n1.id) and not await repo.deactivate_note(n1.id)
    assert notes_block([]) == "" and "[manual] x" in notes_block([ProjectNote(project="p", note="x")])


async def test_memory_api_and_json_snapshot(tmp_path):
    repo = JsonFileRepository(tmp_path / "tasks.json")
    orch = make(FakeRouter(), repo=repo)
    app = create_app(orch)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/memory", json={"project": "sample-project", "note": "tests live in tests/, one file per feature"})
            assert r.status_code == 201 and r.json()["kind"] == "manual" and r.json()["id"] == 1
            assert (await c.post("/memory", json={"note": "x", "kind": "nope"})).status_code == 422
            r = await c.get("/memory", params={"project": "sample-project"})
            assert [n["note"] for n in r.json()["notes"]] == ["tests live in tests/, one file per feature"] and "manual" in r.json()["kinds"]
            assert (await c.delete("/memory/1")).json() == {"id": 1, "active": False}
            assert (await c.delete("/memory/1")).status_code == 404
            assert (await c.get("/memory", params={"project": "sample-project"})).json()["notes"] == []
            assert (await c.get("/memory", params={"project": "sample-project", "active": "false"})).json()["notes"][0]["active"] is False
            cfg = (await c.get("/config")).json()
            assert cfg["git"] == {"enabled": True, "repo": "example/asdlc-sample-calc", "base": "main"}
            assert (await c.get("/healthz")).json()["workspace"] is True
            assert (await c.get("/workspace")).json()["reachable"] is True
    again = JsonFileRepository(tmp_path / "tasks.json")
    assert [n.active for n in await again.list_notes(active=False)] == [False]


async def test_workspace_gc_removes_finished_clones_only():
    from datetime import timedelta

    ws = FakeWorkspace()
    router = FakeRouter(coder=[coder_result(), coder_result()], testing=[testing_result(), testing_result()])
    orch = make(router, ws)
    done = await orch.run_task((await orch.create(TaskSpec(goal="old"))).id)
    fresh = await orch.run_task((await orch.create(TaskSpec(goal="fresh"))).id)
    waiting = await orch.create(TaskSpec(goal="waiting"))  # never ran: queued
    done.updated_at = done.updated_at - timedelta(hours=30)
    waiting.updated_at = waiting.updated_at - timedelta(hours=30)
    await orch.repo.save(done)
    await orch.repo.save(waiting)
    out = await orch.gc_workspaces(24)
    assert out["removed"] == [done.id] and out["errors"] == [] and ws.removed == {done.id}
    assert (await orch.repo.get(done.id)).workspace_removed is True and (await orch.repo.get(fresh.id)).workspace_removed is False
    assert (await orch.gc_workspaces(24))["removed"] == []  # idempotent
    ev = next(e for e in await orch.repo.list_events(kinds=["workspace"]) if e.data.get("op") == "remove")
    assert "clone removed after 24 h" in ev.text


async def test_workspace_client_maps_http_errors_to_workspace_errors():
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/workspace/tasks/ok":
            return httpx.Response(200, json={"task_id": "ok", "dir": "tasks/ok", "branch": "asdlc/ok", "head": "h", "repo": "o/r"})
        if request.url.path == "/workspace/tasks/bad":
            return httpx.Response(409, json={"error": "git clone failed: no such branch"})
        return httpx.Response(500, text="boom")

    client = WorkspaceClient("http://toolserver.test", transport=httpx.MockTransport(handler))
    assert (await client.create("ok", "o/r", "main"))["branch"] == "asdlc/ok"
    try:
        await client.create("bad")
    except WorkspaceError as exc:
        assert "409" in str(exc) and "no such branch" in str(exc)
    else:
        raise AssertionError("expected WorkspaceError")
    try:
        await client.remove("x")
    except WorkspaceError as exc:
        assert "500" in str(exc)
    unreachable = WorkspaceClient("http://127.0.0.1:9")
    assert (await unreachable.health())["reachable"] is False
    assert clone_relative({"sample-project/a.py": "x", "./b.py": "y", "c/d.py": "z"}, "sample-project") == {"a.py": "x", "b.py": "y", "c/d.py": "z"}


def test_pr_text_for_a_bare_task():
    task = Task(spec=TaskSpec(goal="fix the divide bug"))
    title, body = prompts.pr_text(task)
    assert title == "fix the divide bug" and body.startswith("## fix the divide bug") and "### Attempts" in body and task.id in body
