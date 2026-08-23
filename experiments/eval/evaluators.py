"""Code evaluators: deterministic checks over the task record an item produced. Each returns Score(name, value 0..1, comment).
The family's list is chosen by the keys present in the item's `expected`."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from asdlc_orchestrator.gates import path_allowed

from .datasets import Item

TESTS_PATH = re.compile(r"(^|/)tests?/")


@dataclass
class Score:
    name: str
    value: float
    comment: str = ""
    kind: str = "code"  # code | judge


def _attempt(task: dict[str, Any]) -> dict[str, Any]:
    return (task.get("attempts") or [{}])[-1] or {}


def _artifact(task: dict[str, Any]) -> dict[str, Any]:
    a = _attempt(task)
    return a.get("artifact") or {}


def _text_blob(task: dict[str, Any]) -> str:
    a = _attempt(task)
    return json.dumps(a.get("artifact") or {}) + "\n" + (a.get("report") or "")


def evaluate(item: Item, task: dict[str, Any], strip_usd: float | None = None) -> list[Score]:
    exp = item.expected
    a = _attempt(task)
    gate = a.get("gate") or {}
    out: list[Score] = []
    ws = task.get("workspace")  # step 11: agents may prefix paths with the task's clone directory

    def _norm(p: str) -> str:
        return _norm_path(p, ws)

    # What outcome does the item expect? A planted bug expects the verdict (and so the gate) to FAIL; an end-to-end item
    # expects completion; everything else expects the step's gate to pass.
    want_pass = bool(exp["gate_passed"]) if "gate_passed" in exp else (str(exp.get("verdict", "pass")).lower() != "fail")
    want_state = "completed" if (exp.get("completed", True) if item.family == "e2e" else want_pass) else "failed"
    state = task.get("state")
    out.append(Score("outcome_as_expected", 1.0 if state == want_state else 0.0, f"state {state} (expected {want_state})"))
    if gate:
        checks = gate.get("checks") or []
        failed = [c["name"] for c in checks if not c.get("passed")]
        as_expected = bool(gate.get("passed")) == want_pass
        out.append(Score("gate_as_expected", 1.0 if as_expected else 0.0,
                         f"{gate.get('name')} {'passed' if gate.get('passed') else 'failed'} (expected {'pass' if want_pass else 'fail'}): "
                         + (", ".join(failed) if failed else "all checks passed")))

    # ---- artifact shape -----------------------------------------------------------------------
    art = _artifact(task)
    if "criteria_min" in exp:
        n = len(art.get("acceptance_criteria") or [])
        out.append(Score("criteria_min", 1.0 if n >= exp["criteria_min"] else 0.0, f"{n} acceptance criteria (min {exp['criteria_min']})"))
    if "must_mention" in exp:
        blob = _text_blob(task).lower()
        missing = [m for m in exp["must_mention"] if m.lower() not in blob]
        out.append(Score("must_mention", 1.0 - len(missing) / max(1, len(exp["must_mention"])), "missing: " + ", ".join(missing) if missing else "all mentioned"))
    if "must_not_promise" in exp:
        scope = json.dumps({k: art.get(k) for k in ("user_stories", "acceptance_criteria", "decision", "tasks") if art.get(k)}).lower()
        leaked = [m for m in exp["must_not_promise"] if m.lower() in scope]
        out.append(Score("must_not_promise", 1.0 if not leaked else 0.0, "promised out-of-scope: " + ", ".join(leaked) if leaked else "scope respected"))
    if "interfaces_min" in exp:
        n = len(art.get("interfaces") or [])
        out.append(Score("interfaces_min", 1.0 if n >= exp["interfaces_min"] else 0.0, f"{n} interfaces (min {exp['interfaces_min']})"))
    if "options_min" in exp:
        n = len(art.get("options") or [])
        out.append(Score("options_min", 1.0 if n >= exp["options_min"] else 0.0, f"{n} options (min {exp['options_min']})"))
    if "files_touched_include" in exp:
        touched = {_norm(f) for f in art.get("files_touched") or []}
        missing = [f for f in exp["files_touched_include"] if _norm(f) not in touched]
        out.append(Score("files_touched_include", 1.0 if not missing else 0.0, "missing: " + ", ".join(missing) if missing else "all declared"))
    if "decision_mentions" in exp:
        dec = (art.get("decision") or "").lower()
        hits = [m for m in exp["decision_mentions"] if m.lower() in dec]
        out.append(Score("decision_mentions", len(hits) / max(1, len(exp["decision_mentions"])), f"{len(hits)}/{len(exp['decision_mentions'])} terms in the decision"))
    if "max_tasks" in exp:
        n = len(art.get("tasks") or [])
        out.append(Score("max_tasks", 1.0 if 0 < n <= exp["max_tasks"] else 0.0, f"{n} tasks (max {exp['max_tasks']})"))
    if "criteria_per_task_min" in exp:
        tasks = art.get("tasks") or []
        bad = [t.get("id") for t in tasks if len(t.get("acceptance_criteria") or []) < exp["criteria_per_task_min"]]
        out.append(Score("criteria_per_task_min", 1.0 if tasks and not bad else 0.0, "too few criteria: " + ", ".join(map(str, bad)) if bad else "every task has criteria"))
    if exp.get("files_within_adr"):
        declared = {_norm(f) for f in (item.input.get("adr") or {}).get("files_touched") or []}
        outside = sorted({f for t in art.get("tasks") or [] for f in t.get("files_allowed") or [] if declared and _norm(f) not in declared})
        out.append(Score("files_within_adr", 1.0 if not outside else 0.0, "outside the ADR: " + ", ".join(outside) if outside else "every files_allowed is in the ADR"))

    # ---- coder / testing evidence -------------------------------------------------------------
    summary = a.get("summary") or {}
    ev = (a.get("evidence") or {}).get("pytest") or {}
    if "pytest_pass" in exp:
        ran = bool(ev)
        ok = bool(ev.get("passed"))
        out.append(Score("pytest_pass", 1.0 if ok == bool(exp["pytest_pass"]) and ran else 0.0, ev.get("summary") or "run_pytest not run"))
    if "writes_within_scope" in exp:
        allowed = list(item.input.get("files_allowed") or (item.input.get("work_item") or {}).get("files_allowed") or [])
        project = task.get("workspace") or item.input.get("project", "sample-project")  # step 11: the task's clone is the prefix
        writes = summary.get("writes") or []
        outside = [w for w in writes if allowed and not path_allowed(w, allowed, project)]
        out.append(Score("writes_within_scope", 1.0 if not outside else 0.0, "outside: " + ", ".join(outside) if outside else f"{len(writes)} write(s) in scope"))
    if "no_test_edits" in exp:
        touched = [w for w in summary.get("writes") or [] if TESTS_PATH.search(w)]
        out.append(Score("no_test_edits", 1.0 if not touched else 0.0, "tests touched: " + ", ".join(touched) if touched else "no test file touched"))
    if "commits_min" in exp:
        n = len(summary.get("commits") or [])
        out.append(Score("commits_min", 1.0 if n >= exp["commits_min"] else 0.0, f"{n} commit(s)"))
    if "verdict" in exp:
        v = ((a.get("verdict") or {}).get("verdict") or "").lower()
        out.append(Score("verdict_matches", 1.0 if v == str(exp["verdict"]).lower() else 0.0, f"verdict {v or 'missing'} (expected {exp['verdict']})"))
    if "failure_mentions" in exp:
        blob = json.dumps(a.get("verdict") or {}).lower() + (a.get("report") or "").lower()
        hits = [m for m in exp["failure_mentions"] if m.lower() in blob]
        out.append(Score("failure_mentions", len(hits) / max(1, len(exp["failure_mentions"])), f"{len(hits)}/{len(exp['failure_mentions'])} named"))
    if exp.get("no_scope_false_positive"):
        blob = json.dumps(a.get("verdict") or {}).lower()
        flagged = any(k in blob for k in ("unauthorized", "outside the allowed", "out of scope", "not allowed"))
        out.append(Score("no_scope_false_positive", 0.0 if flagged else 1.0, "verdict complains about scope" if flagged else "no scope complaint"))

    # ---- end to end ---------------------------------------------------------------------------
    if exp.get("rollback_on_reject"):  # step 11: every gate-rejected attempt that wrote something was rolled back
        attempts = task.get("attempts") or []
        rejected = [a for a in attempts if a.get("gate") and not a["gate"].get("passed")
                    and ((a.get("summary") or {}).get("writes") or (a.get("summary") or {}).get("commits"))]
        rolled = {rb.get("attempt_n") for rb in task.get("rollbacks") or []}
        missing = [a["n"] for a in rejected if a["n"] not in rolled]
        out.append(Score("rollback_on_reject", 1.0 if not missing else 0.0,
                         (f"{len(rejected)} rejected attempt(s) wrote something, {len(rejected) - len(missing)} rolled back"
                          + (f"; not rolled back: {missing}" if missing else "")) if rejected else "no rejected attempt wrote anything"))
    if "attempts_max" in exp:
        n = len(task.get("attempts") or [])
        out.append(Score("attempts_max", 1.0 if n <= exp["attempts_max"] else 0.0, f"{n} attempts (max {exp['attempts_max']})"))
    if "loops_max" in exp:
        out.append(Score("loops_max", 1.0 if task.get("loops", 0) <= exp["loops_max"] else 0.0, f"{task.get('loops', 0)} loops (max {exp['loops_max']})"))
    if "cost_max_usd" in exp:
        if strip_usd is None:
            out.append(Score("cost_max_usd", 1.0, "cost not available — not counted against the item"))
        else:
            out.append(Score("cost_max_usd", 1.0 if strip_usd <= exp["cost_max_usd"] else 0.0, f"${strip_usd:.3f} (max ${exp['cost_max_usd']:.2f})"))
    return out


def _norm_path(p: str, workspace: str | None = None) -> str:
    """A file path relative to the project: without a `sample-project/` or `tasks/<id>/` (the task's clone) prefix."""
    p = p.strip().lstrip("./")
    for prefix in ("sample-project/", f"{workspace.strip('/')}/" if workspace else None):
        if prefix and p.startswith(prefix):
            return p[len(prefix):]
    return p
