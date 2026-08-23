"""The messages agents receive — deterministic, bounded context passing.

Each step gets exactly what it needs: the request for the PDM, request+spec for the
Architect, spec+ADR for the Tech Lead, one work item (+ ADR interfaces) for the Coder,
the work item's acceptance criteria for the Testing agent. Long fields are truncated;
full documents live in the workspace (docs/…) and agents may read_file them.
The artifact schemas are injected from schemas.py — the single source of truth.
"""

from __future__ import annotations

import json
from typing import Any

from .models import FeatureRequest, Task, TaskSpec
from .registry import PipelineStep
from .schemas import schema_text

MAX_FIELD = 1500      # chars per long text field
MAX_DOC = 6000        # chars for an embedded JSON document
VERDICT_SCHEMA = '{"verdict": "pass" | "fail", "summary": "<one paragraph>", "failures": ["<what is wrong>"], "feedback_for_coder": "<concrete fix instructions>"}'


def _t(s: Any, n: int = MAX_FIELD) -> str:
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


def _doc(obj: Any, n: int = MAX_DOC) -> str:
    return _t(json.dumps(obj, indent=1, ensure_ascii=False), n)


def _bullets(items: list[str] | None) -> str:
    return "\n".join(f"- {_t(i, 300)}" for i in (items or [])) or "- (none)"


def _feedback(feedback: str | None, who: str = "the previous step") -> str:
    if not feedback:
        return ""
    return (f"\n\nYour previous attempt did not pass {who}. Feedback:\n{_t(feedback, 2500)}\n"
            "Address every point, then produce the complete result again.")


def _artifact_rules(kind: str, path: str | None) -> str:
    where = path or f"docs/{kind}.json"
    return (f"\nOutput rules (strict):\n"
            f"1. Write the final {kind.upper()} as JSON to `{where}` with write_file (relative to the project directory).\n"
            f"2. Finish your answer with a one-paragraph summary (the JSON file is what the next agent and the gate read).\n"
            f"3. The JSON must validate against this schema:\n{schema_text(kind)}")


# ---- feature pipeline --------------------------------------------------------------
def request_block(req: FeatureRequest) -> str:
    return (f"Feature request: {req.title}\n\n{_t(req.description, 4000)}\n\n"
            f"Constraints:\n{_bullets(req.constraints)}\nOut of scope:\n{_bullets(req.out_of_scope)}\n"
            f"Acceptance hints from the requester:\n{_bullets(req.acceptance_hints)}")


def spec_text(task: Task, step: PipelineStep, feedback: str | None) -> str:
    req = task.spec.request
    assert req is not None
    return (f"Project directory: {task.spec.project}\nTask id: {task.id}\n\n{request_block(req)}\n\n"
            "Your job: turn this request into a specification. Explore the project briefly (list_files, read_file) so the "
            "user stories and acceptance criteria fit the existing code. Save a copy of the request to "
            f"`docs/requests/{task.id}.md` for provenance." + _artifact_rules("spec", step.artifact_path) + _feedback(feedback, "the spec gate"))


def design_text(task: Task, step: PipelineStep, feedback: str | None) -> str:
    req = task.spec.request
    return (f"Project directory: {task.spec.project}\n\n"
            + (f"{request_block(req)}\n\n" if req else "")
            + f"Specification (docs/spec.json):\n{_doc(task.artifacts.spec)}\n\n"
            "Your job: write an Architecture Decision Record for implementing this specification in THIS project. "
            "Read the relevant existing files first. Consider at least two options, decide, and define the concrete "
            "interfaces (function signatures) the Coder will implement and the Testing agent will verify."
            + _artifact_rules("adr", step.artifact_path) + _feedback(feedback, "the ADR gate"))


def plan_text(task: Task, step: PipelineStep, feedback: str | None) -> str:
    return (f"Project directory: {task.spec.project}\n\n"
            f"Specification (docs/spec.json):\n{_doc(task.artifacts.spec, 3500)}\n\n"
            f"ADR (docs/adr):\n{_doc(task.artifacts.adr, 3500)}\n\n"
            "Your job: break the ADR into 1–3 concrete, bounded tasks for a Coder agent. Each task must list the exact "
            "files the Coder may write (`files_allowed`, relative to the project directory) and checkable acceptance criteria "
            "(ideally named tests). Tasks run in order.\n"
            "Scope rule: a task that implements or changes behaviour MUST list the test file that covers it in files_allowed "
            "(the ADR's files_touched names them, e.g. tests/test_power.py) — the Coder cannot write a file that is not listed, "
            "and the Testing agent fails an item whose criteria have no test. Never list files the ADR does not touch."
            + _artifact_rules("plan", step.artifact_path) + _feedback(feedback, "the plan gate"))


def implement_text(task: Task, step: PipelineStep, feedback: str | None) -> str:
    item = task.work_item()
    if item is None:  # code pipeline / ad-hoc: the plain goal
        text = f"Project directory: {task.spec.project}\nTask: {task.spec.goal}"
        return text + _feedback(feedback, "verification")
    adr = task.artifacts.adr or {}
    interfaces = adr.get("interfaces") or []
    iface_lines = [f"{i.get('name')}: {i.get('signature')} — {i.get('description')}" for i in interfaces]
    return (f"Project directory: {task.spec.project}\n"
            f"Work item {item.get('id')}: {item.get('title')}\n{_t(item.get('description'), 2000)}\n\n"
            f"Files you may write (and nothing else): {', '.join(item.get('files_allowed') or [])}\n"
            f"Acceptance criteria:\n{_bullets(item.get('acceptance_criteria'))}\n\n"
            f"Architecture decision: {_t(adr.get('decision'), 800)}\n"
            f"Interfaces to implement:\n{_bullets(iface_lines)}\n\n"
            "Read the existing code first (list_files, read_file), implement the change, write or extend the allowed test "
            "file so the acceptance criteria are covered, run run_pytest on the project after every write_file, and git_commit when green."
            + _feedback(feedback, "verification"))


def coder_changes(task: Task, step: PipelineStep) -> tuple[list[str] | None, list[str]]:
    """What the Coder wrote for the work item being verified (all its implement attempts), relative to the project,
    plus its commits. None = not recorded (attempts persisted before the orchestrator tracked writes)."""
    target = step.on_fail or "implement"
    prefix = f"{task.spec.project}/"
    writes: set[str] = set()
    commits: list[str] = []
    known = False
    for a in task.attempts:
        if a.step != target or a.work_item != task.cursor.work_item:
            continue
        summary = a.summary or {}
        if "writes" in summary:
            known = True
            writes.update(w[len(prefix):] if w.startswith(prefix) else w for w in summary.get("writes") or [])
        elif "write_file" not in (summary.get("tools") or []):
            known = True  # an older record, but it shows no write_file at all
        commits.extend(summary.get("commits") or [])
    return (sorted(writes) if known else None), commits


def verify_text(task: Task, step: PipelineStep, feedback: str | None = None) -> str:
    item = task.work_item()
    criteria = item.get("acceptance_criteria") if item else None
    spec = task.artifacts.spec or {}
    spec_ac = [f"{c.get('id')}: given {c.get('given')}, when {c.get('when')}, then {c.get('then')}" for c in (spec.get("acceptance_criteria") or [])]
    scope = (f"Work item {item.get('id')}: {item.get('title')}\nAcceptance criteria:\n{_bullets(criteria)}\n"
             f"Allowed files for that work item: {', '.join(item.get('files_allowed') or [])}\n"
             + (f"Feature-level acceptance criteria:\n{_bullets(spec_ac)}\n" if spec_ac else "")
             if item else f"Acceptance criteria: {task.spec.goal}\n")
    writes, commits = coder_changes(task, step)
    if writes is None:
        changed = "not recorded for this attempt — judge the acceptance criteria only, not scope"
    elif writes:
        changed = "files written: " + ", ".join(writes) + (f"; commits: {', '.join(commits)}" if commits else "")
    else:
        changed = "none — the Coder changed no file (it judged the work already done)" + (f"; commits: {', '.join(commits)}" if commits else "")
    return (f"Project directory: {task.spec.project}\n"
            "You are verifying work done by another agent. Do not modify anything.\n"
            f"{scope}"
            f"Changes made by the Coder for this work item (tool evidence recorded by the orchestrator — authoritative): {changed}\n"
            "Scope rule: judge scope ONLY on that change list against the allowed files. Files that already exist in the "
            "project come from earlier features; they are not changes and never a scope violation. Never infer changes "
            "from list_files.\n"
            "Procedure: 1) list_files on the project and read_file the relevant source and test files; "
            "2) run_pytest on the project directory; 3) judge whether the acceptance criteria are met and whether the "
            "files the Coder wrote are within the allowed scope.\n"
            f"Finish with exactly one JSON object as the last thing in your answer: {VERDICT_SCHEMA}")


def text_for(step: PipelineStep, task: Task, feedback: str | None) -> str:
    if step.artifact_kind == "spec":
        return spec_text(task, step, feedback)
    if step.artifact_kind == "adr":
        return design_text(task, step, feedback)
    if step.artifact_kind == "plan":
        return plan_text(task, step, feedback)
    if step.gate == "testing_verdict":
        return verify_text(task, step, feedback)
    return implement_text(task, step, feedback)


# kept for callers that only have a TaskSpec (experiments)
def implement_text_for_spec(spec: TaskSpec, feedback: str | None = None) -> str:
    return f"Project directory: {spec.project}\nTask: {spec.goal}" + _feedback(feedback, "verification")
