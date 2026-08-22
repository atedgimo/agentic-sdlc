"""Deterministic quality gates between agents.

A gate looks at *evidence* — the tool calls and tool results in the agent's A2A
history (see a2a.history_to_events) and, for the Testing agent, its final JSON
verdict — and returns a GateResult. It never trusts prose: an agent saying
"all tests pass" without a run_pytest result that says passed=true fails the gate.

    coder_evidence   : last run_pytest passed, and no write_file touched tests/
    testing_verdict  : last run_pytest passed AND the verdict JSON says "pass"
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from .models import GateResult

TESTS_PATH = re.compile(r"(^|/)tests?/")
Events = list[dict[str, Any]]


def tool_events(events: Events, name: str) -> list[dict[str, Any]]:
    return [e for e in events if e["type"] == "tool" and e["name"] == name]


def last_pytest(events: Events) -> dict[str, Any] | None:
    runs = tool_events(events, "run_pytest")
    return runs[-1] if runs else None


def _pytest_summary(run: dict[str, Any] | None) -> str:
    resp = (run or {}).get("response") or {}
    return str(resp.get("summary") or resp.get("output_tail") or "no pytest output")[:300]


def coder_evidence(events: Events, final_text: str = "") -> GateResult:
    reasons: list[str] = []
    run = last_pytest(events)
    if run is None:
        reasons.append("no run_pytest evidence: the Coder never ran the tests")
    elif not (run.get("response") or {}).get("passed"):
        reasons.append(f"run_pytest did not pass: {_pytest_summary(run)}")
    touched = sorted({str(e["args"].get("path", "")) for e in tool_events(events, "write_file")
                      if TESTS_PATH.search(str(e["args"].get("path", "")))})
    if touched:
        reasons.append("test files were modified: " + ", ".join(touched))
    passed = not reasons
    feedback = None if passed else (
        "Your previous attempt did not pass the Coder gate: " + "; ".join(reasons)
        + ". Re-run run_pytest on the project after your changes and only finish when it reports passed=true."
    )
    return GateResult(name="coder_evidence", passed=passed, reasons=reasons, feedback=feedback)


def parse_verdict(text: str | None) -> dict[str, Any] | None:
    """Find the last JSON object in `text` that has a 'verdict' key (fenced or bare)."""
    if not text:
        return None
    ends = [i for i, ch in enumerate(text) if ch == "}"]
    for start in (i for i in range(len(text) - 1, -1, -1) if text[i] == "{"):
        for end in reversed([e for e in ends if e > start]):
            try:
                obj = json.loads(text[start:end + 1])
            except ValueError:
                continue
            if isinstance(obj, dict) and "verdict" in obj:
                return obj
    return None


def testing_verdict(events: Events, final_text: str = "") -> GateResult:
    reasons: list[str] = []
    run = last_pytest(events)
    if run is None:
        reasons.append("no run_pytest evidence: the Testing agent never ran the tests")
    elif not (run.get("response") or {}).get("passed"):
        reasons.append(f"run_pytest did not pass: {_pytest_summary(run)}")
    verdict = parse_verdict(final_text)
    if verdict is None:
        reasons.append("no verdict JSON in the Testing agent's final answer")
    elif str(verdict.get("verdict", "")).lower() != "pass":
        failures = verdict.get("failures") or []
        reasons.append("verdict: fail" + (f" — {'; '.join(map(str, failures))[:300]}" if failures else ""))
    passed = not reasons
    feedback = None
    if not passed:
        parts = []
        if verdict and verdict.get("feedback_for_coder"):
            parts.append(str(verdict["feedback_for_coder"]))
        if verdict and verdict.get("failures"):
            parts.append("Failures: " + "; ".join(map(str, verdict["failures"])))
        if run is not None and not (run.get("response") or {}).get("passed"):
            parts.append("pytest: " + _pytest_summary(run))
        feedback = " ".join(parts) or "; ".join(reasons)
    return GateResult(name="testing_verdict", passed=passed, reasons=reasons, feedback=feedback)


GATES: dict[str, Callable[[Events, str], GateResult]] = {
    "coder_evidence": coder_evidence,
    "testing_verdict": testing_verdict,
}


def evaluate(name: str | None, events: Events, final_text: str) -> GateResult:
    if name is None:
        return GateResult(name="none", passed=True)
    return GATES[name](events, final_text or "")
