"""Deterministic quality gates between agents.

A gate looks at *evidence* — the tool calls and tool results in the agent's A2A history
(a2a.history_to_events) and the agent's final message — and returns a GateResult. It never
trusts prose.

    coder_evidence   : last run_pytest passed, and no write_file touched tests/            (code pipeline)
    coder_scope      : coder_evidence + every write_file path is inside the work item's files_allowed
    testing_verdict  : last run_pytest passed AND the verdict JSON says "pass"
    spec_schema / adr_schema / plan_schema : the echoed JSON validates against schemas.Spec/ADR/Plan
                       AND a write_file to the artifact's path happened (the file exists for the next agent)

Gate functions take (events, final_text, ctx) where ctx carries step/work-item context
(files_allowed, artifact_path). Extra keys are ignored.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from pydantic import ValidationError

from .models import GateResult
from .schemas import ARTIFACTS, REQUIRED_KEY

TESTS_PATH = re.compile(r"(^|/)tests?/")
Events = list[dict[str, Any]]
Ctx = dict[str, Any]


# ---- helpers ---------------------------------------------------------------------
def tool_events(events: Events, name: str) -> list[dict[str, Any]]:
    return [e for e in events if e["type"] == "tool" and e["name"] == name]


def last_pytest(events: Events) -> dict[str, Any] | None:
    runs = tool_events(events, "run_pytest")
    return runs[-1] if runs else None


def written_paths(events: Events) -> list[str]:
    return [str(e["args"].get("path", "")) for e in tool_events(events, "write_file")]


def _pytest_summary(run: dict[str, Any] | None) -> str:
    resp = (run or {}).get("response") or {}
    return str(resp.get("summary") or resp.get("output_tail") or "no pytest output")[:300]


def _norm(path: str) -> str:
    return path.strip().lstrip("./")


def path_allowed(path: str, allowed: list[str], project: str | None = None) -> bool:
    """`path` (as the agent wrote it) matches an allowed entry, with or without the project prefix."""
    p = _norm(path)
    candidates = {p}
    if project and p.startswith(_norm(project) + "/"):
        candidates.add(p[len(_norm(project)) + 1:])
    for a in allowed:
        a = _norm(a)
        if a in candidates or (project and _norm(project) + "/" + a in candidates):
            return True
    return False


def parse_last_json(text: str | None, required_key: str | None = None) -> dict[str, Any] | None:
    """The last JSON object in `text` (fenced or bare) that contains `required_key` (if given)."""
    if not text:
        return None
    ends = [i for i, ch in enumerate(text) if ch == "}"]
    for start in (i for i in range(len(text) - 1, -1, -1) if text[i] == "{"):
        for end in reversed([e for e in ends if e > start]):
            try:
                obj = json.loads(text[start:end + 1])
            except ValueError:
                continue
            if isinstance(obj, dict) and (required_key is None or required_key in obj):
                return obj
    return None


def parse_verdict(text: str | None) -> dict[str, Any] | None:
    return parse_last_json(text, "verdict")


# ---- gates -------------------------------------------------------------------------
def coder_evidence(events: Events, final_text: str = "", ctx: Ctx | None = None) -> GateResult:
    reasons: list[str] = []
    run = last_pytest(events)
    if run is None:
        reasons.append("no run_pytest evidence: the Coder never ran the tests")
    elif not (run.get("response") or {}).get("passed"):
        reasons.append(f"run_pytest did not pass: {_pytest_summary(run)}")
    touched = sorted({p for p in written_paths(events) if TESTS_PATH.search(p)})
    if touched:
        reasons.append("test files were modified: " + ", ".join(touched))
    passed = not reasons
    feedback = None if passed else (
        "Your previous attempt did not pass the Coder gate: " + "; ".join(reasons)
        + ". Re-run run_pytest on the project after your changes and only finish when it reports passed=true."
    )
    return GateResult(name="coder_evidence", passed=passed, reasons=reasons, feedback=feedback)


def coder_scope(events: Events, final_text: str = "", ctx: Ctx | None = None) -> GateResult:
    """coder_evidence, but tests may be *added* when listed in files_allowed; every write must be allowed."""
    ctx = ctx or {}
    allowed: list[str] = list(ctx.get("files_allowed") or [])
    project = ctx.get("project")
    reasons: list[str] = []
    run = last_pytest(events)
    if run is None:
        reasons.append("no run_pytest evidence: the Coder never ran the tests")
    elif not (run.get("response") or {}).get("passed"):
        reasons.append(f"run_pytest did not pass: {_pytest_summary(run)}")
    if allowed:
        outside = sorted({p for p in written_paths(events) if not path_allowed(p, allowed, project)})
        if outside:
            reasons.append("files outside the task's allowed scope were written: " + ", ".join(outside)
                           + f" (allowed: {', '.join(allowed)})")
    else:
        touched = sorted({p for p in written_paths(events) if TESTS_PATH.search(p)})
        if touched:
            reasons.append("test files were modified: " + ", ".join(touched))
    passed = not reasons
    feedback = None if passed else (
        "Your previous attempt did not pass the Coder gate: " + "; ".join(reasons)
        + ". Only write the files listed as allowed, re-run run_pytest, and finish when it reports passed=true."
    )
    return GateResult(name="coder_scope", passed=passed, reasons=reasons, feedback=feedback)


def testing_verdict(events: Events, final_text: str = "", ctx: Ctx | None = None) -> GateResult:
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


def _artifact_gate(kind: str) -> Callable[[Events, str, Ctx | None], GateResult]:
    model = ARTIFACTS[kind]
    key = REQUIRED_KEY[kind]

    def gate(events: Events, final_text: str = "", ctx: Ctx | None = None) -> GateResult:
        ctx = ctx or {}
        reasons: list[str] = []
        artifact: dict[str, Any] | None = None
        want = ctx.get("artifact_path")
        project = ctx.get("project")
        # 1st source: the document the agent actually wrote to the workspace (evidence = artifact);
        # 2nd source: the JSON echoed at the end of its answer.
        raw: dict[str, Any] | None = None
        for e in reversed(tool_events(events, "write_file")):
            p = str(e["args"].get("path", ""))
            if want and (path_allowed(p, [want], project) or p.endswith(want)):
                try:
                    cand = json.loads(str(e["args"].get("content", "")))
                except ValueError:
                    continue
                if isinstance(cand, dict) and key in cand:
                    raw = cand
                    break
        if raw is None:
            raw = parse_last_json(final_text, key)
        if raw is None:
            reasons.append(f"no {kind} JSON (with a '{key}' key) written to {want or 'the artifact path'} or echoed at the end of the answer")
        else:
            try:
                artifact = model.model_validate(raw).model_dump(mode="json")
            except ValidationError as exc:
                errs = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:8]]
                reasons.append(f"{kind} does not match the schema: " + "; ".join(errs))
        if want:
            if not any(path_allowed(p, [want], project) or p.endswith(want) for p in written_paths(events)):
                reasons.append(f"no write_file evidence for {want} (the next agent reads it from the workspace)")
        passed = not reasons
        feedback = None if passed else (
            f"Your previous {kind} did not pass the hand-off gate: " + "; ".join(reasons)
            + f". Fix it, write it to {want or 'the required path'} with write_file, and repeat the full JSON as the last thing in your answer."
        )
        return GateResult(name=f"{kind}_schema", passed=passed, reasons=reasons, feedback=feedback, artifact=artifact if passed else None)

    gate.__name__ = f"{kind}_schema"
    return gate


spec_schema = _artifact_gate("spec")
adr_schema = _artifact_gate("adr")
plan_schema = _artifact_gate("plan")

GATES: dict[str, Callable[..., GateResult]] = {
    "coder_evidence": coder_evidence,
    "coder_scope": coder_scope,
    "testing_verdict": testing_verdict,
    "spec_schema": spec_schema,
    "adr_schema": adr_schema,
    "plan_schema": plan_schema,
}


def evaluate(name: str | None, events: Events, final_text: str, ctx: Ctx | None = None) -> GateResult:
    if name is None:
        return GateResult(name="none", passed=True)
    return GATES[name](events, final_text or "", ctx or {})
