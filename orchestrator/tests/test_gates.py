"""Deterministic gates: decided from tool evidence, never from prose."""

from asdlc_orchestrator import gates
from asdlc_orchestrator.a2a import final_text, history_to_events
from tests.fakes import coder_result, testing_result


def test_coder_gate_passes_on_the_real_fixture(a2a_result):
    g = gates.coder_evidence(history_to_events(a2a_result), final_text(a2a_result))
    assert g.passed and g.reasons == [] and g.feedback is None


def test_coder_gate_fails_without_pytest_evidence():
    g = gates.coder_evidence(history_to_events(coder_result(ran_pytest=False)))
    assert not g.passed and "never ran the tests" in g.reasons[0] and "run_pytest" in g.feedback


def test_coder_gate_fails_when_pytest_failed():
    g = gates.coder_evidence(history_to_events(coder_result(pytest_passed=False)))
    assert not g.passed and "2 failed" in g.reasons[0]


def test_coder_gate_fails_when_tests_are_touched():
    g = gates.coder_evidence(history_to_events(coder_result(touch_tests=True)))
    assert not g.passed and any("tests/test_calc.py" in r for r in g.reasons)


def test_testing_gate_passes_on_the_real_fixture(a2a_testing_result):
    events = history_to_events(a2a_testing_result)
    run = [e for e in events if e["type"] == "tool" and e["name"] == "run_pytest"][-1]
    assert run["response"]["passed"] is True  # MCP result normalised to its structured payload
    g = gates.testing_verdict(events, final_text(a2a_testing_result))
    assert g.passed and gates.parse_verdict(final_text(a2a_testing_result))["verdict"] == "pass"


def test_testing_gate_pass():
    r = testing_result()
    g = gates.testing_verdict(history_to_events(r), final_text(r))
    assert g.passed


def test_testing_gate_prose_pass_without_evidence_fails():
    r = testing_result(pytest_passed=False, verdict="pass")
    g = gates.testing_verdict(history_to_events(r), final_text(r))
    assert not g.passed and "run_pytest did not pass" in g.reasons[0] and "pytest:" in g.feedback


def test_testing_gate_fail_verdict_carries_feedback():
    r = testing_result(pytest_passed=True, verdict="fail", feedback="divide must raise ValueError on zero")
    g = gates.testing_verdict(history_to_events(r), final_text(r))
    assert not g.passed and "verdict: fail" in g.reasons[0]
    assert "divide must raise ValueError" in g.feedback and "Failures:" in g.feedback


def test_testing_gate_missing_json_fails_but_does_not_crash():
    r = testing_result(verdict=None)
    g = gates.testing_verdict(history_to_events(r), final_text(r))
    assert not g.passed and "no verdict JSON" in g.reasons[0]


def test_parse_verdict_finds_last_json_object_fenced_or_bare():
    assert gates.parse_verdict('blah {"verdict": "fail"} and then {"verdict": "pass", "x": 1}')["verdict"] == "pass"
    assert gates.parse_verdict("```json\n{\"verdict\": \"fail\", \"failures\": [\"a\"]}\n```")["failures"] == ["a"]
    assert gates.parse_verdict("no json here {not json}") is None
    assert gates.parse_verdict("") is None


def test_unknown_gate_name_is_rejected_by_pipeline():
    import pytest
    from asdlc_orchestrator.registry import AgentRef, Pipeline, PipelineStep

    with pytest.raises(ValueError, match="unknown gate"):
        Pipeline(agents={"a": AgentRef(name="a", a2a_url="http://x/")}, pipelines={"p": [PipelineStep(step="s", agent="a", gate="nope")]})
    with pytest.raises(ValueError, match="on_fail"):
        Pipeline(agents={"a": AgentRef(name="a", a2a_url="http://x/")}, pipelines={"p": [PipelineStep(step="s", agent="a", on_fail="ghost")]})
