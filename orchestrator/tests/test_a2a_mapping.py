"""A2A history → events mapping, on a real Coder run (fixtures/a2a_task.json)."""

from asdlc_orchestrator import a2a


def test_fixture_is_a_completed_task(a2a_result):
    assert a2a_result["status"]["state"] == "completed"


def test_events_pair_every_tool_call_with_its_response(a2a_result):
    events = a2a.history_to_events(a2a_result)
    tools = [e for e in events if e["type"] == "tool"]
    assert len(tools) == 7
    assert all(t["response"] is not None for t in tools)
    assert {t["name"] for t in tools} <= {"list_files", "read_file", "write_file", "run_pytest", "git_commit"}


def test_llm_turns_carry_usage_and_final_text(a2a_result):
    events = a2a.history_to_events(a2a_result)
    llm = [e for e in events if e["type"] == "llm"]
    assert llm and all(e["usage"] and e["usage"]["input"] > 0 for e in llm)
    assert llm[-1]["text"] and not llm[-1]["calls"]
    assert events[0]["type"] == "user" and sum(e["type"] == "user" for e in events) == 1


def test_summary_and_final_text(a2a_result):
    s = a2a.summarize(a2a.history_to_events(a2a_result))
    assert s["tool_calls"] == 7 and s["llm_turns"] >= 3 and s["usage"]["total"] > 0
    assert "passed" in a2a.final_text(a2a_result).lower()


def test_unwrap_rejects_errors():
    import pytest

    with pytest.raises(a2a.A2AError):
        a2a._unwrap({"jsonrpc": "2.0", "error": {"code": -32600, "message": "bad"}})
    with pytest.raises(a2a.A2AError):
        a2a._unwrap({"jsonrpc": "2.0", "result": "not-an-object"})
