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

from .models import GateCheck, GateResult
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
def _result(name: str, checks: list[GateCheck], tail: str, artifact: dict[str, Any] | None = None,
            feedback: str | None = None) -> GateResult:
    reasons = [c.detail or c.name for c in checks if not c.passed]
    passed = not reasons
    fb = None if passed else (feedback or (tail.format(reasons="; ".join(reasons))))
    return GateResult(name=name, passed=passed, reasons=reasons, feedback=fb, checks=checks, artifact=artifact if passed else None)


def _pytest_checks(events: Events, who: str) -> tuple[list[GateCheck], dict[str, Any] | None]:
    run = last_pytest(events)
    ok = bool((run or {}).get("response", {}).get("passed")) if run else False
    return [
        GateCheck(name="run_pytest was run", passed=run is not None,
                  detail=None if run is not None else f"no run_pytest evidence: the {who} never ran the tests"),
        GateCheck(name="run_pytest passed", passed=ok,
                  detail=(None if ok else (f"run_pytest did not pass: {_pytest_summary(run)}" if run else "run_pytest did not pass: not run"))),
    ], run


def coder_evidence(events: Events, final_text: str = "", ctx: Ctx | None = None) -> GateResult:
    checks, _ = _pytest_checks(events, "Coder")
    touched = sorted({p for p in written_paths(events) if TESTS_PATH.search(p)})
    checks.append(GateCheck(name="no test file modified", passed=not touched,
                            detail=None if not touched else "test files were modified: " + ", ".join(touched)))
    return _result("coder_evidence", checks,
                   "Your previous attempt did not pass the Coder gate: {reasons}. "
                   + ("This task forbids creating or modifying test files — implement the change in the source files only, even if the task "
                      "text mentions a test file, and do not write under tests/ again. " if touched else "")
                   + "Re-run run_pytest on the project after your changes and only finish when it reports passed=true.")


def coder_scope(events: Events, final_text: str = "", ctx: Ctx | None = None) -> GateResult:
    """coder_evidence, but tests may be *added* when listed in files_allowed; every write must be allowed."""
    ctx = ctx or {}
    allowed: list[str] = list(ctx.get("files_allowed") or [])
    project = ctx.get("project")
    checks, _ = _pytest_checks(events, "Coder")
    if allowed:
        outside = sorted({p for p in written_paths(events) if not path_allowed(p, allowed, project)})
        checks.append(GateCheck(name="every write inside files_allowed", passed=not outside,
                                detail=None if not outside else "files outside the task's allowed scope were written: " + ", ".join(outside)
                                + f" (allowed: {', '.join(allowed)})"))
    else:
        touched = sorted({p for p in written_paths(events) if TESTS_PATH.search(p)})
        checks.append(GateCheck(name="no test file modified", passed=not touched,
                                detail=None if not touched else "test files were modified: " + ", ".join(touched)))
    return _result("coder_scope", checks,
                   "Your previous attempt did not pass the Coder gate: {reasons}. Only write the files listed as allowed, re-run "
                   "run_pytest, and finish when it reports passed=true.")


def testing_verdict(events: Events, final_text: str = "", ctx: Ctx | None = None) -> GateResult:
    checks, run = _pytest_checks(events, "Testing agent")
    verdict = parse_verdict(final_text)
    checks.append(GateCheck(name="verdict JSON in the final answer", passed=verdict is not None,
                            detail=None if verdict is not None else "no verdict JSON in the Testing agent's final answer"))
    is_pass = verdict is not None and str(verdict.get("verdict", "")).lower() == "pass"
    failures = (verdict or {}).get("failures") or []
    checks.append(GateCheck(name="verdict is pass", passed=is_pass,
                            detail=None if is_pass else ("verdict: fail" + (f" — {'; '.join(map(str, failures))[:300]}" if failures else "")
                                                         if verdict is not None else "no verdict")))
    feedback = None
    if any(not c.passed for c in checks):
        parts = []
        if verdict and verdict.get("feedback_for_coder"):
            parts.append(str(verdict["feedback_for_coder"]))
        if failures:
            parts.append("Failures: " + "; ".join(map(str, failures)))
        if run is not None and not (run.get("response") or {}).get("passed"):
            parts.append("pytest: " + _pytest_summary(run))
        feedback = " ".join(parts) or None
    return _result("testing_verdict", checks, "{reasons}", feedback=feedback)


def _limit(model: Any, field: str, attr: str) -> int | None:
    for m in getattr(model.model_fields[field], "metadata", []):
        if hasattr(m, attr):
            return int(getattr(m, attr))
    return None


def _plan_shape_checks(doc: dict[str, Any]) -> list[GateCheck]:
    from .schemas import Plan, WorkItem

    tasks = doc.get("tasks") or []
    max_tasks = _limit(Plan, "tasks", "max_length")
    max_files = _limit(WorkItem, "files_allowed", "max_length")
    bad_title = [t.get("id") or "?" for t in tasks if not str(t.get("title") or "").strip()]
    bad_files = [t.get("id") or "?" for t in tasks if not t.get("files_allowed")]
    bad_ac = [t.get("id") or "?" for t in tasks if not t.get("acceptance_criteria")]
    too_many = (max_tasks is not None and len(tasks) > max_tasks) or (
        max_files is not None and any(len(t.get("files_allowed") or []) > max_files for t in tasks))
    limit_label = (f"≤ {max_tasks} tasks" if max_tasks else "a bounded number of tasks") + (f", ≤ {max_files} files each" if max_files else "")
    return [
        GateCheck(name="every task has a title", passed=not bad_title, detail=None if not bad_title else "tasks without a title: " + ", ".join(bad_title)),
        GateCheck(name="every task has files_allowed", passed=not bad_files, detail=None if not bad_files else "tasks without files_allowed: " + ", ".join(bad_files)),
        GateCheck(name="every task has acceptance criteria", passed=not bad_ac, detail=None if not bad_ac else "tasks without acceptance criteria: " + ", ".join(bad_ac)),
        GateCheck(name=limit_label, passed=not too_many, detail=None if not too_many else f"the plan exceeds {limit_label}"),
    ]


def _artifact_gate(kind: str) -> Callable[[Events, str, Ctx | None], GateResult]:
    model = ARTIFACTS[kind]
    key = REQUIRED_KEY[kind]

    def gate(events: Events, final_text: str = "", ctx: Ctx | None = None) -> GateResult:
        ctx = ctx or {}
        checks: list[GateCheck] = []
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
        checks.append(GateCheck(name=f"{kind} JSON found (written or echoed)", passed=raw is not None,
                                detail=None if raw is not None else
                                f"no {kind} JSON (with a '{key}' key) written to {want or 'the artifact path'} or echoed at the end of the answer"))
        if raw is not None:
            try:
                artifact = model.model_validate(raw).model_dump(mode="json")
                checks.append(GateCheck(name=f"{kind} matches the schema", passed=True))
            except ValidationError as exc:
                errs = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:8]]
                checks.append(GateCheck(name=f"{kind} matches the schema", passed=False, detail=f"{kind} does not match the schema: " + "; ".join(errs)))
            if kind == "plan":
                checks.extend(_plan_shape_checks(raw))
        if want:
            written = any(path_allowed(p, [want], project) or p.endswith(want) for p in written_paths(events))
            checks.append(GateCheck(name=f"written to {want}", passed=written,
                                    detail=None if written else f"no write_file evidence for {want} (the next agent reads it from the workspace)"))
        return _result(f"{kind}_schema", checks,
                       f"Your previous {kind} did not pass the hand-off gate: {{reasons}}. Fix it, write it to {want or 'the required path'} "
                       "with write_file, and repeat the full JSON as the last thing in your answer.", artifact=artifact)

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
