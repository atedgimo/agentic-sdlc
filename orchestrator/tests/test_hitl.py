"""The full feature pipeline with human approvals: pause, approve, request changes, cancel, retry, restart recovery."""

import pytest

from asdlc_orchestrator.models import FeatureRequest, TaskSpec, TaskState
from tests.fakes import ADR, PLAN, SPEC, FakeRouter, artifact_result, coder_result, testing_result

REQ = FeatureRequest(title="Add power and sqrt", description="The calculator needs power() and sqrt() with validation.",
                     constraints=["no new dependencies"], acceptance_hints=["power(2, 10) == 1024"], source="api")


def full_router(n_items: int = 2, **over) -> FakeRouter:
    q = dict(pdm=[artifact_result("spec")], architect=[artifact_result("adr")], techlead=[artifact_result("plan")],
             coder=[coder_result(writes=["sample-project/calc.py", f"sample-project/tests/test_{w}.py"]) for w in ("power", "sqrt")][:n_items],
             testing=[testing_result() for _ in range(n_items)])
    q.update(over)
    return FakeRouter(**q)


async def test_feature_pauses_at_every_handoff_and_completes_after_approvals(make_orchestrator):
    router = full_router()
    orch = make_orchestrator(router)
    task = await orch.create(TaskSpec(request=REQ))
    assert task.cursor.pipeline == "feature" and task.spec.goal == REQ.title and task.max_loops == 3

    expected = [("spec", "pdm", "spec"), ("design", "architect", "adr"), ("plan", "techlead", "plan"),
                ("implement", "coder", None), ("verify", "testing", None), ("implement", "coder", None), ("verify", "testing", None)]
    for i, (step, agent, kind) in enumerate(expected):
        task = await orch.run_task(task.id)
        assert task.state is TaskState.awaiting_approval, f"stop {i}: {task.state} {task.attempts[-1].gate}"
        assert task.pending.step == step and task.pending.artifact_kind == kind
        assert task.attempts[-1].agent == agent and task.attempts[-1].gate.passed
        if kind:
            assert task.artifacts.get(kind) is not None and task.attempts[-1].artifact == task.artifacts.get(kind)
        task = await orch.decide(task.id, "approve")
    assert task.state is TaskState.completed
    assert [(a.step, a.work_item) for a in task.attempts] == [("spec", None), ("design", None), ("plan", None),
                                                              ("implement", 0), ("verify", 0), ("implement", 1), ("verify", 1)]
    assert len(task.decisions) == 7 and all(d.decision == "approve" for d in task.decisions)
    # context passing: the Architect saw the spec, the Tech Lead saw the ADR, the Coder saw its work item + interfaces
    assert SPEC["title"] in router.calls[1][1] and ADR["decision"] in router.calls[2][1]
    assert "Work item T1" in router.calls[3][1] and "tests/test_power.py" in router.calls[3][1] and "power(base: float" in router.calls[3][1]
    assert "Work item T2" in router.calls[5][1]
    # the Testing agent got the work item's criteria and the spec's
    assert "tests/test_power.py passes" in router.calls[4][1] and "AC-1" in router.calls[4][1]


async def test_auto_approve_runs_the_whole_feature_unattended(make_orchestrator):
    orch = make_orchestrator(full_router())
    task = await orch.run_task((await orch.create(TaskSpec(request=REQ, auto_approve=True))).id)
    assert task.state is TaskState.completed and task.decisions == [] and len(task.attempts) == 7


async def test_request_changes_reruns_the_step_with_the_comment(make_orchestrator):
    router = full_router(pdm=[artifact_result("spec"), artifact_result("spec")])
    orch = make_orchestrator(router)
    task = await orch.run_task((await orch.create(TaskSpec(request=REQ))).id)
    assert task.pending.step == "spec"
    task = await orch.decide(task.id, "changes", "Add an acceptance criterion for negative exponents")
    assert task.state is TaskState.running and task.pending is None
    task = await orch.run_task(task.id)
    assert task.state is TaskState.awaiting_approval and task.pending.step == "spec" and task.loops == 0
    assert "negative exponents" in task.attempts[1].input_context and "Requested by the human reviewer" in router.calls[1][1]
    with pytest.raises(ValueError):
        await orch.decide(task.id, "changes", None)  # a comment is required


async def test_cancel_and_invalid_transitions(make_orchestrator):
    orch = make_orchestrator(full_router())
    task = await orch.run_task((await orch.create(TaskSpec(request=REQ))).id)
    with pytest.raises(ValueError):
        await orch.decide(task.id, "retry")  # not escalated
    task = await orch.decide(task.id, "cancel")
    assert task.state is TaskState.cancelled and task.decisions[-1].decision == "cancel"
    assert (await orch.run_task(task.id)).state is TaskState.cancelled  # nothing runs anymore
    with pytest.raises(ValueError):
        await orch.decide(task.id, "approve")


async def test_artifact_gate_failure_loops_then_escalates_and_retry_resumes(make_orchestrator):
    bad = artifact_result("spec", artifact={"title": "x", "acceptance_criteria": []})  # has the key, fails the schema
    router = full_router(pdm=[bad, bad, bad, artifact_result("spec")])
    orch = make_orchestrator(router)
    task = await orch.run_task((await orch.create(TaskSpec(request=REQ))).id)
    assert task.state is TaskState.escalated and task.loops == 2 and task.escalation["step"] == "spec"  # spec step: max_loops=2
    assert "does not match the schema" in task.attempts[0].gate.reasons[0]
    assert "problem" in task.attempts[1].input_context  # validation errors fed back
    task = await orch.decide(task.id, "retry", "Please follow the schema exactly")
    assert task.state is TaskState.running and task.loops == 0 and task.escalation is None
    task = await orch.run_task(task.id)
    assert task.state is TaskState.awaiting_approval and task.pending.step == "spec"
    assert "Please follow the schema exactly" in task.attempts[3].input_context


async def test_artifact_gate_requires_write_file_evidence(make_orchestrator):
    router = full_router(pdm=[artifact_result("spec", write=False), artifact_result("spec")])
    orch = make_orchestrator(router)
    task = await orch.run_task((await orch.create(TaskSpec(request=REQ))).id)
    assert task.attempts[0].gate.passed is False and "no write_file evidence for docs/spec.json" in task.attempts[0].gate.reasons[0]
    assert task.state is TaskState.awaiting_approval and task.loops == 1


async def test_coder_scope_gate_rejects_writes_outside_allowed_files(make_orchestrator):
    router = full_router(coder=[coder_result(writes=["sample-project/calc.py", "sample-project/other.py"]),
                                coder_result(writes=["sample-project/calc.py", "sample-project/tests/test_power.py"]),
                                coder_result(writes=["calc.py", "tests/test_sqrt.py"])])
    orch = make_orchestrator(router)
    task = await orch.run_task((await orch.create(TaskSpec(request=REQ, auto_approve=True))).id)
    assert task.state is TaskState.completed
    bad = task.attempts[3]
    assert bad.step == "implement" and bad.gate.passed is False and "other.py" in bad.gate.reasons[0]
    assert task.attempts[4].step == "implement" and task.attempts[4].gate.passed  # retried with feedback
    assert "other.py" in task.attempts[4].input_context


async def test_work_item_loops_are_independent(make_orchestrator):
    router = full_router(testing=[testing_result(verdict="fail", feedback="wrong"), testing_result(), testing_result()],
                         coder=[coder_result(writes=["calc.py", "tests/test_power.py"])] * 2 + [coder_result(writes=["calc.py", "tests/test_sqrt.py"])])
    orch = make_orchestrator(router)
    task = await orch.run_task((await orch.create(TaskSpec(request=REQ, auto_approve=True))).id)
    assert task.state is TaskState.completed
    assert [(a.step, a.work_item) for a in task.attempts[3:]] == [("implement", 0), ("verify", 0), ("implement", 0), ("verify", 0), ("implement", 1), ("verify", 1)]
    assert task.loops == 0  # reset when moving to the next work item


async def test_restart_recovery_marks_open_attempt_and_resumes(make_orchestrator, tmp_path):
    router = full_router()
    orch = make_orchestrator(router)
    task = await orch.create(TaskSpec(request=REQ, auto_approve=True))
    task.state = TaskState.running  # simulate: the process died mid-attempt
    from asdlc_orchestrator.models import Attempt
    task.attempts.append(Attempt(n=1, step="spec", agent="pdm"))
    await orch.repo.save(task)
    ids = await orch.recover()
    assert ids == [task.id]
    task = await orch.repo.get(task.id)
    assert task.attempts[0].state is TaskState.failed and "restart" in task.attempts[0].error
    task = await orch.run_task(task.id)
    assert task.state is TaskState.completed and task.attempts[1].step == "spec"


async def test_code_pipeline_unchanged_and_adhoc(make_orchestrator, a2a_result):
    router = FakeRouter(coder=[coder_result(), a2a_result], testing=[testing_result()])
    orch = make_orchestrator(router)
    task = await orch.run_task((await orch.create(TaskSpec(goal="make the tests pass"))).id)
    assert task.state is TaskState.completed and task.cursor.pipeline == "code" and task.decisions == []
    adhoc = await orch.run_task((await orch.create(TaskSpec(goal="g", agent="coder"))).id)
    assert adhoc.state is TaskState.completed and adhoc.cursor.pipeline == "adhoc" and adhoc.attempts[0].gate.name == "none"


async def test_unknown_pipeline_is_rejected(make_orchestrator):
    orch = make_orchestrator(FakeRouter())
    with pytest.raises(KeyError):
        await orch.create(TaskSpec(goal="g", pipeline="nope"))


async def test_artifact_is_read_from_the_written_file_when_the_answer_has_no_json(make_orchestrator):
    from tests.fakes import build_result, SPEC
    import json as _json
    r = build_result([("write_file", {"path": "sample-project/docs/spec.json", "content": _json.dumps(SPEC)},
                       {"path": "sample-project/docs/spec.json", "bytes": 1, "created": True})], "Spec written, summary only.")
    router = full_router(pdm=[r])
    orch = make_orchestrator(router)
    task = await orch.run_task((await orch.create(TaskSpec(request=REQ))).id)
    assert task.state is TaskState.awaiting_approval and task.artifacts.spec["title"] == SPEC["title"]
