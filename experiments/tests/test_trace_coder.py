"""Offline tests for the A2A-history → events mapping (fixture from a real Coder run)."""

import json
from pathlib import Path

import trace_coder as tc

FIXTURE = Path(__file__).resolve().parents[2] / "orchestrator" / "tests" / "fixtures" / "a2a_task.json"


def load() -> dict:
    return json.loads(FIXTURE.read_text())["result"]


def test_fixture_is_a_completed_task():
    task = load()
    assert task["status"]["state"] == "completed"


def test_events_pair_every_tool_call_with_its_response():
    events = tc.history_to_events(load())
    tools = [e for e in events if e["type"] == "tool"]
    assert len(tools) == 7
    assert all(t["response"] is not None for t in tools)
    assert {t["name"] for t in tools} <= {"list_files", "read_file", "write_file", "run_pytest", "git_commit"}


def test_llm_turns_carry_usage_and_final_text():
    events = tc.history_to_events(load())
    llm = [e for e in events if e["type"] == "llm"]
    assert llm and all(e["usage"] and e["usage"]["input"] > 0 for e in llm)
    assert llm[-1]["text"] and not llm[-1]["calls"]  # final report turn
    assert events[0]["type"] == "user" and sum(e["type"] == "user" for e in events) == 1


def test_summary_and_final_text():
    task = load()
    s = tc.summarize(tc.history_to_events(task))
    assert s["tool_calls"] == 7 and s["llm_turns"] >= 3 and s["usage"]["total"] > 0
    assert "5 passed" in tc.final_text(task) or "passed" in tc.final_text(task).lower()
