"""The Coder↔Testing loop engine: pass/pass, fail→fix→pass, escalation, rate-limit retries, ad-hoc single agent."""

from asdlc_orchestrator.models import TaskSpec, TaskState
from tests.fakes import FakeRouter, coder_result, testing_result


async def test_happy_path_two_steps(make_orchestrator):
    router = FakeRouter(coder=[coder_result()], testing=[testing_result()])
    orch = make_orchestrator(router)
    task = await orch.create(TaskSpec(goal="make the tests pass"))
    assert task.max_loops == 3
    done = await orch.run_task(task.id)
    assert done.state is TaskState.completed and done.loops == 0
    assert [(a.step, a.agent, a.gate.passed) for a in done.attempts] == [("implement", "coder", True), ("verify", "testing", True)]
    assert done.attempts[1].verdict["verdict"] == "pass"
    assert [c[0] for c in router.calls] == ["coder", "testing"]
    assert "Acceptance criteria: make the tests pass" in router.calls[1][1]


async def test_testing_failure_loops_back_with_feedback_then_completes(make_orchestrator):
    router = FakeRouter(coder=[coder_result(), coder_result()],
                        testing=[testing_result(verdict="fail", feedback="divide must raise ValueError on zero"), testing_result()])
    orch = make_orchestrator(router)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.completed and done.loops == 1
    assert [a.step for a in done.attempts] == ["implement", "verify", "implement", "verify"]
    assert done.attempts[1].gate.passed is False and "verdict: fail" in done.attempts[1].gate.reasons[0]
    # the third attempt (coder again) received the feedback
    assert "divide must raise ValueError" in done.attempts[2].input_context
    assert "did not pass verification" in router.calls[2][1] and "divide must raise ValueError" in router.calls[2][1]


async def test_coder_gate_failure_retries_coder_itself(make_orchestrator):
    router = FakeRouter(coder=[coder_result(ran_pytest=False), coder_result()], testing=[testing_result()])
    orch = make_orchestrator(router)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.completed and done.loops == 1
    assert [a.step for a in done.attempts] == ["implement", "implement", "verify"]
    assert "never ran the tests" in done.attempts[0].gate.reasons[0]


async def test_escalates_after_max_loops(make_orchestrator):
    router = FakeRouter(coder=[coder_result()] * 5, testing=[testing_result(verdict="fail", feedback="still wrong")] * 5)
    orch = make_orchestrator(router)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g", max_loops=2))).id)
    assert done.state is TaskState.escalated and done.loops == 2
    assert [a.step for a in done.attempts] == ["implement", "verify", "implement", "verify", "implement", "verify"]
    assert done.escalation["reason"].startswith("testing_verdict failed 3 times") and "still wrong" in done.escalation["feedback"]
    assert (await orch.repo.get(done.id)).state is TaskState.escalated


async def test_rate_limit_is_retried_not_failed(make_orchestrator):
    limited = testing_result(verdict=None, state="failed")
    limited["history"][-1]["parts"][0]["text"] = "429 RESOURCE_EXHAUSTED: quota exceeded, retry in 12s"
    router = FakeRouter(coder=[RuntimeError("HTTP 429 Too Many Requests"), coder_result()], testing=[limited, testing_result()])
    orch = make_orchestrator(router, retry_backoff=0.0)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.completed
    assert done.attempts[0].retries == 1 and done.attempts[1].retries == 1
    assert len(router.calls) == 4


async def test_non_rate_limit_error_fails_the_task(make_orchestrator):
    router = FakeRouter(coder=[RuntimeError("connection refused")])
    orch = make_orchestrator(router)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.failed and done.attempts[0].error == "RuntimeError: connection refused"


async def test_agent_non_completed_state_loops_then_escalates(make_orchestrator):
    bad = coder_result(); bad["status"] = {"state": "failed"}
    router = FakeRouter(coder=[bad] * 3)
    orch = make_orchestrator(router)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g", max_loops=1))).id)
    assert done.state is TaskState.escalated and "state 'failed'" in done.attempts[0].gate.reasons[0]


async def test_ad_hoc_single_agent_run_has_no_gate(make_orchestrator, a2a_result):
    router = FakeRouter(coder=[a2a_result])
    orch = make_orchestrator(router)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g", agent="coder"))).id)
    assert done.state is TaskState.completed and len(done.attempts) == 1 and done.attempts[0].gate.name == "none"


async def test_unknown_agent_fails(make_orchestrator):
    orch = make_orchestrator(FakeRouter())
    done = await orch.run_task((await orch.create(TaskSpec(goal="g", agent="nope"))).id)
    assert done.state is TaskState.failed and "unknown agent" in done.attempts[0].error


async def test_failed_task_with_error_in_status_message_or_empty_output_is_retried(make_orchestrator):
    from asdlc_orchestrator.a2a import final_text

    silent = coder_result(); silent["status"] = {"state": "failed"}
    silent["history"] = [m for m in silent["history"] if not (m["role"] == "agent" and m["parts"][0]["kind"] == "text")]
    assert final_text(silent) == ""
    loud = coder_result(); loud["status"] = {"state": "failed", "message": {"kind": "message", "role": "agent", "parts": [{"kind": "text", "text": "429 RESOURCE_EXHAUSTED"}]}}
    loud["history"] = silent["history"]
    assert "429" in final_text(loud)
    router = FakeRouter(coder=[silent, loud, coder_result()], testing=[testing_result()])
    orch = make_orchestrator(router, retry_backoff=0.0)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.completed and done.attempts[0].retries == 2 and len(router.calls) == 4


async def test_malformed_function_call_is_retried_once(make_orchestrator):
    glitch = coder_result()
    glitch["status"] = {"state": "failed"}
    glitch["history"][-1]["parts"][0]["text"] = "Malformed function call: print(default_api.write_file(path = \"calc.py\", content = ..."
    router = FakeRouter(coder=[glitch, coder_result()], testing=[testing_result()])
    orch = make_orchestrator(router, retry_backoff=0.0)
    done = await orch.run_task((await orch.create(TaskSpec(goal="g"))).id)
    assert done.state is TaskState.completed and done.attempts[0].retries == 1 and len(router.calls) == 3
