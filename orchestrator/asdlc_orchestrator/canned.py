"""Canned A2A results in kagent's shape — used by the tests and by the demo backend.

`build_result()` fabricates a Task with one agent turn per tool call and a final text turn;
the helpers below produce what each agent of the pipeline typically returns.
"""

from __future__ import annotations

import json
import uuid
from typing import Any


def _msg(role: str, parts: list[dict[str, Any]], usage: bool = False) -> dict[str, Any]:
    m: dict[str, Any] = {"role": role, "kind": "message", "messageId": uuid.uuid4().hex, "parts": parts}
    if usage:
        m["metadata"] = {"kagent_usage_metadata": {"promptTokenCount": 100, "candidatesTokenCount": 10, "totalTokenCount": 110}}
    return m


def _call(name: str, args: dict[str, Any], cid: str) -> dict[str, Any]:
    return {"kind": "data", "data": {"id": cid, "name": name, "args": args}, "metadata": {"kagent_type": "function_call"}}


def _resp(name: str, response: Any, cid: str) -> dict[str, Any]:
    return {"kind": "data", "data": {"id": cid, "name": name, "response": response}, "metadata": {"kagent_type": "function_response"}}


def build_result(tool_calls: list[tuple[str, dict[str, Any], Any]], final: str, state: str = "completed") -> dict[str, Any]:
    history = [_msg("user", [{"kind": "text", "text": "task"}])]
    for i, (name, args, response) in enumerate(tool_calls):
        cid = f"call_{i}"
        history.append(_msg("agent", [_call(name, args, cid)], usage=True))
        history.append(_msg("agent", [_resp(name, response, cid)]))
    history.append(_msg("agent", [{"kind": "text", "text": final}], usage=True))
    tid = uuid.uuid4().hex
    return {"id": tid, "contextId": f"ctx-{tid[:8]}", "status": {"state": state}, "history": history}


# ---- kagent HITL shapes (tool approval, as emitted by kagent 0.9.12) --------------------------
def confirmation_part(call_id: str | None, name: str, args: dict[str, Any], confirmation_id: str = "conf-1") -> dict[str, Any]:
    return {"kind": "data",
            "data": {"id": confirmation_id, "name": "adk_request_confirmation",
                     "args": {"originalFunctionCall": {"id": call_id, "name": name, "args": args},
                              "toolConfirmation": {"hint": f"Tool '{name}' requires approval before execution.", "confirmed": False, "payload": None}}},
            "metadata": {"kagent_type": "function_call", "kagent_is_long_running": True}}


def split_at_tool(result: dict[str, Any], tool: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """(history before the first `tool` call, the rest, the call's data)."""
    for i, m in enumerate(result["history"]):
        for part in m.get("parts", []):
            if (part.get("metadata") or {}).get("kagent_type") == "function_call" and (part.get("data") or {}).get("name") == tool:
                return result["history"][:i], result["history"][i:], part["data"]
    raise ValueError(f"no {tool} call in the canned result")


def paused_result(result: dict[str, Any], tool: str = "git_commit", confirmation_id: str = "conf-1") -> dict[str, Any]:
    """The task as kagent returns it when the run pauses before `tool`: input-required, the confirmation request last."""
    head, _, call = split_at_tool(result, tool)
    return {"id": result["id"], "contextId": result.get("contextId"), "status": {"state": "input-required"},
            "history": head + [_msg("agent", [confirmation_part(call.get("id"), call["name"], call.get("args") or {}, confirmation_id)])]}


def rejected_result(result: dict[str, Any], tool: str, reason: str | None, confirmation_id: str = "conf-1") -> dict[str, Any]:
    """The finished task after the reviewer rejected `tool`: the agent adapts and ends without that call."""
    head, _, call = split_at_tool(result, tool)
    final = (f"The {tool} call was rejected by the reviewer" + (f" ({reason})" if reason else "")
             + "; I left the changes uncommitted. Final pytest summary: 5 passed.")
    return {"id": result["id"], "contextId": result.get("contextId"), "status": {"state": "completed"},
            "history": head + [_msg("agent", [confirmation_part(call.get("id"), call["name"], call.get("args") or {}, confirmation_id)]),
                               _msg("agent", [{"kind": "text", "text": final}], usage=True)]}


def _pytest(passed: bool) -> tuple[str, dict[str, Any], Any]:
    return ("run_pytest", {"path": "sample-project"},
            {"passed": passed, "exit_code": 0 if passed else 1,
             "summary": "5 passed in 0.01s" if passed else "2 failed, 3 passed in 0.02s", "output_tail": ""})


def coder_result(pytest_passed: bool = True, touch_tests: bool = False, ran_pytest: bool = True,
                 writes: list[str] | None = None) -> dict[str, Any]:
    paths = writes or ["sample-project/tests/test_calc.py" if touch_tests else "sample-project/calc.py"]
    calls: list[tuple[str, dict[str, Any], Any]] = [("read_file", {"path": "sample-project/calc.py"}, "def add(a, b): ...")]
    for p in paths:
        calls.append(("write_file", {"path": p, "content": "..."}, {"path": p, "bytes": 10, "created": False}))
    if ran_pytest:
        calls.append(_pytest(pytest_passed))
    calls.append(("git_commit", {"message": "fix", "path": "sample-project"}, {"commit": "abc1234", "files": ["calc.py"]}))
    return build_result(calls, "Done. Final pytest summary: 5 passed. Commit abc1234.")


def testing_result(pytest_passed: bool = True, verdict: str | None = "pass", feedback: str = "", state: str = "completed") -> dict[str, Any]:
    calls: list[tuple[str, dict[str, Any], Any]] = [
        ("list_files", {"path": "sample-project"}, ["calc.py", "tests/", "tests/test_calc.py"]),
        ("read_file", {"path": "sample-project/tests/test_calc.py"}, "import calc ..."),
        _pytest(pytest_passed),
    ]
    if verdict is None:
        final = "I ran the tests and everything looks fine to me."
    else:
        final = ("Here is my verdict.\n```json\n" + json.dumps({"verdict": verdict, "summary": "checked",
                 "failures": [] if verdict == "pass" else ["test_divide_by_zero fails"],
                 "feedback_for_coder": feedback}) + "\n```")
    return build_result(calls, final, state=state)


SPEC = {
    "title": "Add power and sqrt", "problem": "The calculator lacks exponentiation and square roots.",
    "user_stories": [{"as_a": "user", "i_want": "power(base, exponent)", "so_that": "I can raise numbers"}],
    "acceptance_criteria": [{"id": "AC-1", "given": "power(2, 10)", "when": "called", "then": "returns 1024"},
                            {"id": "AC-2", "given": "sqrt(-1)", "when": "called", "then": "raises ValueError"}],
    "constraints": ["no new dependencies"], "out_of_scope": ["CLI"], "open_questions": [],
}
ADR = {
    "title": "Implement power and sqrt in calc.py", "status": "proposed",
    "context": "calc.py holds plain functions; tests live in tests/.",
    "options": [{"name": "math module", "pros": ["stdlib"], "cons": []}, {"name": "manual loops", "pros": [], "cons": ["slow"]}],
    "decision": "Use the math module inside plain functions in calc.py with explicit validation.",
    "consequences": ["two new functions"], "risks": ["float precision"],
    "interfaces": [{"name": "power", "signature": "power(base: float, exponent: float) -> float", "description": "base ** exponent"},
                   {"name": "sqrt", "signature": "sqrt(x: float) -> float", "description": "raises ValueError for x < 0"}],
    "files_touched": ["calc.py", "tests/test_power.py", "tests/test_sqrt.py"],
}
PLAN = {
    "tasks": [
        {"id": "T1", "title": "Implement power", "description": "Add power(base, exponent) to calc.py with tests.",
         "files_allowed": ["calc.py", "tests/test_power.py"], "acceptance_criteria": ["tests/test_power.py passes"], "depends_on": []},
        {"id": "T2", "title": "Implement sqrt", "description": "Add sqrt(x) to calc.py raising ValueError for negatives, with tests.",
         "files_allowed": ["calc.py", "tests/test_sqrt.py"], "acceptance_criteria": ["tests/test_sqrt.py passes"], "depends_on": ["T1"]},
    ],
    "standards": {"coverage_min": None, "lint": None},
}


def artifact_result(kind: str, artifact: dict[str, Any] | None = None, path: str | None = None, write: bool = True,
                    state: str = "completed") -> dict[str, Any]:
    doc = artifact if artifact is not None else {"spec": SPEC, "adr": ADR, "plan": PLAN}[kind]
    path = path or {"spec": "docs/spec.json", "adr": "docs/adr/0001-decision.json", "plan": "docs/plan.json"}[kind]
    calls: list[tuple[str, dict[str, Any], Any]] = [("list_files", {"path": "sample-project"}, ["calc.py", "tests/"])]
    if write:
        calls.append(("write_file", {"path": f"sample-project/{path}", "content": json.dumps(doc)},
                      {"path": f"sample-project/{path}", "bytes": 100, "created": True}))
    final = f"Here is the {kind}.\n```json\n{json.dumps(doc)}\n```"
    return build_result(calls, final, state=state)
