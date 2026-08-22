"""Synthetic A2A results (kagent shape) and fake A2A clients shared by the tests."""

from __future__ import annotations

import json
import uuid
from typing import Any


# ---- synthetic A2A results in kagent's shape ------------------------------------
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
    """An A2A Task with one agent turn per tool call and a final text turn."""
    history = [_msg("user", [{"kind": "text", "text": "task"}])]
    for i, (name, args, response) in enumerate(tool_calls):
        cid = f"call_{i}"
        history.append(_msg("agent", [_call(name, args, cid)], usage=True))
        history.append(_msg("agent", [_resp(name, response, cid)]))
    history.append(_msg("agent", [{"kind": "text", "text": final}], usage=True))
    return {"id": uuid.uuid4().hex, "status": {"state": state}, "history": history}


def coder_result(pytest_passed: bool = True, touch_tests: bool = False, ran_pytest: bool = True) -> dict[str, Any]:
    calls: list[tuple[str, dict[str, Any], Any]] = [
        ("read_file", {"path": "sample-project/calc.py"}, "def add(a, b): ..."),
        ("write_file", {"path": "sample-project/tests/test_calc.py" if touch_tests else "sample-project/calc.py", "content": "..."},
         {"path": "sample-project/calc.py", "bytes": 10, "created": False}),
    ]
    if ran_pytest:
        calls.append(("run_pytest", {"path": "sample-project"},
                      {"passed": pytest_passed, "exit_code": 0 if pytest_passed else 1,
                       "summary": "5 passed in 0.01s" if pytest_passed else "2 failed, 3 passed in 0.02s", "output_tail": ""}))
    calls.append(("git_commit", {"message": "fix", "path": "sample-project"}, {"commit": "abc1234", "files": ["calc.py"]}))
    return build_result(calls, "Done. Final pytest summary: 5 passed. Commit abc1234.")


def testing_result(pytest_passed: bool = True, verdict: str | None = "pass", feedback: str = "", state: str = "completed") -> dict[str, Any]:
    calls: list[tuple[str, dict[str, Any], Any]] = [
        ("list_files", {"path": "sample-project"}, ["calc.py", "tests/", "tests/test_calc.py"]),
        ("read_file", {"path": "sample-project/tests/test_calc.py"}, "import calc ..."),
        ("run_pytest", {"path": "sample-project"},
         {"passed": pytest_passed, "exit_code": 0 if pytest_passed else 1,
          "summary": "5 passed in 0.01s" if pytest_passed else "1 failed, 4 passed in 0.02s", "output_tail": ""}),
    ]
    if verdict is None:
        final = "I ran the tests and everything looks fine to me."
    else:
        final = ("Here is my verdict.\n```json\n" + json.dumps({"verdict": verdict, "summary": "checked",
                 "failures": [] if verdict == "pass" else ["test_divide_by_zero fails"],
                 "feedback_for_coder": feedback}) + "\n```")
    return build_result(calls, final, state=state)


# ---- routing fake client: agent name (from the URL) → queue of results / exceptions ----
class FakeRouter:
    def __init__(self, **queues: list[Any]) -> None:
        self.queues: dict[str, list[Any]] = {k: list(v) for k, v in queues.items()}
        self.calls: list[tuple[str, str]] = []  # (agent, text)

    def client(self, url: str) -> "FakeClient":
        agent = url.rstrip("/").rsplit("/", 1)[-1]
        return FakeClient(self, agent)


class FakeClient:
    def __init__(self, router: FakeRouter, agent: str) -> None:
        self.router, self.agent = router, agent

    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]:
        self.router.calls.append((self.agent, text))
        queue = self.router.queues.get(self.agent)
        if not queue:
            raise RuntimeError(f"no canned result for agent {self.agent!r}")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeA2A:
    """Single-agent fake kept for the simplest tests."""

    def __init__(self, result: dict[str, Any] | None = None, error: Exception | None = None):
        self.result, self.error, self.calls = result, error, []

    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]:
        self.calls.append(text)
        if self.error:
            raise self.error
        assert self.result is not None
        return self.result


