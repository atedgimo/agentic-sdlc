"""Code evaluators over fixture task records, the report aggregation and the threshold check."""

from __future__ import annotations

from eval.datasets import Item
from eval.evaluators import evaluate
from eval.report import aggregate, check


def record(state="completed", gate=None, artifact=None, summary=None, verdict=None, evidence=None, report="", loops=0, attempts=1):
    a = {"n": 1, "step": "x", "agent": "x", "gate": gate, "artifact": artifact, "summary": summary or {}, "verdict": verdict,
         "evidence": evidence or {}, "report": report}
    return {"state": state, "loops": loops, "attempts": [a] * attempts, "trace_id": "t"}


def by_name(scores):
    return {s.name: s for s in scores}


def test_spec_evaluators():
    item = Item(id="p", family="pdm", input={}, expected={"criteria_min": 2, "must_mention": ["percent", "36"], "must_not_promise": ["README"]})
    art = {"title": "Percent helper", "acceptance_criteria": [{"id": "AC-1", "given": "percent(12, 300)", "when": "called", "then": "returns 36"},
                                                               {"id": "AC-2", "given": "x", "when": "y", "then": "z"}], "user_stories": [{"as_a": "u", "i_want": "README updated", "so_that": "s"}]}
    s = by_name(evaluate(item, record(gate={"name": "spec_schema", "passed": True, "checks": [{"name": "a", "passed": True}]}, artifact=art)))
    assert s["outcome_as_expected"].value == 1 and s["gate_as_expected"].value == 1 and s["criteria_min"].value == 1
    assert s["must_mention"].value == 1 and s["must_not_promise"].value == 0 and "README" in s["must_not_promise"].comment


def test_adr_and_plan_evaluators():
    adr_item = Item(id="a", family="architect", input={}, expected={"interfaces_min": 2, "options_min": 2, "files_touched_include": ["calc.py"], "decision_mentions": ["math", "ValueError"]})
    adr = {"interfaces": [{"name": "p"}, {"name": "s"}], "options": [{"name": "o1"}, {"name": "o2"}], "files_touched": ["sample-project/calc.py"], "decision": "Use the math module"}
    s = by_name(evaluate(adr_item, record(artifact=adr)))
    assert s["interfaces_min"].value == 1 and s["options_min"].value == 1 and s["files_touched_include"].value == 1 and s["decision_mentions"].value == 0.5
    plan_item = Item(id="t", family="techlead", input={"adr": {"files_touched": ["calc.py", "tests/test_calc.py"]}}, expected={"max_tasks": 3, "files_within_adr": True, "criteria_per_task_min": 1})
    plan = {"tasks": [{"id": "T1", "files_allowed": ["calc.py"], "acceptance_criteria": ["x"]}, {"id": "T2", "files_allowed": ["cli.py"], "acceptance_criteria": []}]}
    s = by_name(evaluate(plan_item, record(artifact=plan)))
    assert s["max_tasks"].value == 1 and s["files_within_adr"].value == 0 and "cli.py" in s["files_within_adr"].comment and s["criteria_per_task_min"].value == 0


def test_coder_and_testing_evaluators():
    coder_item = Item(id="c", family="coder", input={"files_allowed": ["calc.py"], "project": "sample-project"},
                      expected={"pytest_pass": True, "writes_within_scope": True, "no_test_edits": True, "commits_min": 1})
    summary = {"writes": ["sample-project/calc.py", "sample-project/tests/test_calc.py"], "commits": []}
    s = by_name(evaluate(coder_item, record(summary=summary, evidence={"pytest": {"passed": True, "summary": "5 passed", "output_tail": ""}})))
    assert s["pytest_pass"].value == 1 and s["writes_within_scope"].value == 0 and s["no_test_edits"].value == 0 and s["commits_min"].value == 0
    t_item = Item(id="t", family="testing", input={}, expected={"verdict": "fail", "failure_mentions": ["test_multiply"], "no_scope_false_positive": True})
    s = by_name(evaluate(t_item, record(state="failed", gate={"name": "testing_verdict", "passed": False, "checks": []}, verdict={"verdict": "fail", "failures": ["test_multiply fails"], "summary": "unauthorized files created"})))
    assert s["verdict_matches"].value == 1 and s["failure_mentions"].value == 1 and s["no_scope_false_positive"].value == 0
    assert s["outcome_as_expected"].value == 1 and s["gate_as_expected"].value == 1  # a planted bug is supposed to fail the gate


def test_e2e_evaluators_and_report():
    item = Item(id="e", family="e2e", input={}, expected={"completed": True, "attempts_max": 3, "loops_max": 1, "cost_max_usd": 0.1})
    s = by_name(evaluate(item, record(attempts=4, loops=2), strip_usd=0.2))
    assert s["outcome_as_expected"].value == 1 and s["attempts_max"].value == 0 and s["loops_max"].value == 0 and s["cost_max_usd"].value == 0
    s2 = by_name(evaluate(item, record(), strip_usd=None))
    assert s2["cost_max_usd"].value == 1 and "not available" in s2["cost_max_usd"].comment
    results = [
        {"family": "pdm", "item": "a", "state": "completed", "scores": [{"name": "x", "value": 1.0, "kind": "code"}, {"name": "judge:s", "value": 0.6, "kind": "judge"}]},
        {"family": "pdm", "item": "b", "state": "completed", "scores": [{"name": "x", "value": 0.5, "kind": "code"}]},
        {"family": "e2e", "item": "c", "error": "boom"},
    ]
    summary = aggregate(results)
    assert summary["pdm"] == {"items": 2, "errors": 0, "code": 0.75, "judge": 0.6, "completed": 1.0}
    ok, lines = check(summary, {"default": {"code": 0.7, "judge": 0.7}, "e2e": {"completed": 1.0}})
    assert not ok and any(l.startswith("FAIL  pdm        judge") for l in lines) and any("e2e        errors" in l for l in lines)
    ok, _ = check({"pdm": summary["pdm"]}, {"default": {"code": 0.7, "judge": 0.5}})
    assert ok


def test_judge_answer_parsing():
    from eval.judge import parse_judge_answer

    assert parse_judge_answer('{"score": 0.7, "reason": "fine"}') == (0.7, "fine")
    assert parse_judge_answer('```json\n{"score": 1.2, "reason": "x"}\n```') == (1.0, "x")
    assert parse_judge_answer('{"score": 0.4, "reason": "truncated mid sen') == (0.4, "truncated mid sen …")
    assert parse_judge_answer("no json here") is None


def test_writes_are_judged_against_the_task_clone_since_step_11():
    item = Item(id="c", family="coder", input={"files_allowed": ["calc.py"], "work_item": {"files_allowed": ["calc.py"]}}, expected={"writes_within_scope": True, "no_test_edits": True})
    rec = record(summary={"writes": ["tasks/abc123/calc.py"]})
    rec["workspace"] = "tasks/abc123"
    s = by_name(evaluate(item, rec))
    assert s["writes_within_scope"].value == 1 and s["no_test_edits"].value == 1
    rec["attempts"][0]["summary"]["writes"] = ["tasks/abc123/tests/test_calc.py"]
    s = by_name(evaluate(item, rec))
    assert s["writes_within_scope"].value == 0 and s["no_test_edits"].value == 0
    legacy = record(summary={"writes": ["sample-project/calc.py"]})  # a pre-step-11 record: no workspace on the task
    assert by_name(evaluate(item, legacy))["writes_within_scope"].value == 1


def test_diff_finds_regressions_improvements_new_and_dropped_items():
    from eval.diff import baseline_name, diff, markdown

    def run(name, rows):
        results = [{"family": f, "item": i, "state": st, "score": sc, "usd": usd, "error": err,
                    "scores": [{"name": "pytest_pass", "value": sc, "kind": "code"}]} for f, i, st, sc, usd, err in rows]
        return {"run": name, "results": results, "summary": aggregate(results)}

    a = run("a", [("coder", "x", "completed", 1.0, 0.010, None), ("coder", "y", "completed", 0.9, 0.020, None),
                  ("coder", "z", "completed", 0.5, 0.010, None), ("coder", "w", "completed", 1.0, 0.020, None),
                  ("pdm", "old", "completed", 1.0, 0.005, None)])
    b = run("b", [("coder", "x", "completed", 1.0, 0.011, None), ("coder", "y", "failed", 0.6, 0.020, None),
                  ("coder", "z", "completed", 0.9, 0.012, None), ("coder", "w", "completed", 1.0, 0.045, None),
                  ("pdm", "new", "completed", 1.0, 0.005, None)])
    d = diff(a, b)
    assert [r["item"] for r in d["regressions"]] == ["coder/w", "coder/y"]
    # a deterministic check flipping 1 → 0 is a regression even when the mean holds (the judge rose)
    a2 = run("a2", [("techlead", "t", "completed", 0.9, 0.004, None)]); b2 = run("b2", [("techlead", "t", "completed", 0.83, 0.004, None)])
    a2["results"][0]["scores"] = [{"name": "files_within_adr", "value": 1.0, "kind": "code"}, {"name": "judge:plan_bounded", "value": 0.4, "kind": "judge"}]
    b2["results"][0]["scores"] = [{"name": "files_within_adr", "value": 0.0, "kind": "code"}, {"name": "judge:plan_bounded", "value": 1.0, "kind": "judge"}]
    d2 = diff(a2, b2)
    assert len(d2["regressions"]) == 1 and "check flipped 1 → 0: files_within_adr" in d2["regressions"][0]["reason"]
    assert "cost $0.020 → $0.045 (+125 %)" in d["regressions"][0]["reason"]  # w: same score, cost up
    assert "0.90 → 0.60" in d["regressions"][1]["reason"] and "pytest_pass" in d["regressions"][1]["reason"]  # y: score down
    assert next(i for i in d["items"] if i["item"] == "coder/z")["status"] == "improved"  # +0.4, cost +20 % is fine
    assert next(i for i in d["items"] if i["item"] == "coder/x")["status"] == "same"
    assert d["new"] == ["pdm/new"] and d["dropped"] == ["pdm/old"] and d["ok"] is False
    md = markdown(d)
    assert "2 regression(s)" in md and "| coder/y |" in md and "New in B: pdm/new" in md and "Not in B: 1 item(s) of A (pdm 1)" in md and "Improved: coder/z" in md
    assert diff(a, a)["ok"] is True and "no regressions" in markdown(diff(a, a))
    assert baseline_name({"baseline": "baseline-1"}) == "baseline-1" and baseline_name({}) is None


def test_adr_and_plan_paths_may_carry_the_clone_prefix_since_step_11():
    plan_item = Item(id="t", family="techlead", input={"adr": {"files_touched": ["calc.py", "tests/test_calc.py"]}}, expected={"files_within_adr": True})
    plan = {"tasks": [{"id": "T1", "files_allowed": ["tasks/a240f0bc7841/calc.py", "tasks/a240f0bc7841/tests/test_calc.py"], "acceptance_criteria": ["x"]}]}
    rec = record(artifact=plan)
    assert by_name(evaluate(plan_item, rec))["files_within_adr"].value == 0  # no workspace on the record → a real drift
    rec["workspace"] = "tasks/a240f0bc7841"
    assert by_name(evaluate(plan_item, rec))["files_within_adr"].value == 1
    adr_item = Item(id="a", family="architect", input={}, expected={"files_touched_include": ["calc.py"]})
    rec2 = record(artifact={"files_touched": ["tasks/x1/calc.py"]}); rec2["workspace"] = "tasks/x1"
    assert by_name(evaluate(adr_item, rec2))["files_touched_include"].value == 1


def test_a_correct_pass_verdict_is_not_sent_to_the_feedback_judge():
    from eval.run import _pass_without_feedback

    item = Item(id="t", family="testing", input={}, expected={"verdict": "pass"}, judge="feedback_actionable")
    ok = {"state": "completed", "attempts": [{"verdict": {"verdict": "pass", "failures": [], "feedback_for_coder": ""}}]}
    assert _pass_without_feedback(ok, item)
    bad = {"state": "completed", "attempts": [{"verdict": {"verdict": "fail", "failures": ["x"], "feedback_for_coder": "fix x"}}]}
    assert not _pass_without_feedback(bad, item)
    assert not _pass_without_feedback(ok, Item(id="t", family="testing", input={}, expected={"verdict": "fail"}, judge="feedback_actionable"))


def test_needs_retry_only_for_unexpected_outcomes():
    from eval.run import needs_retry

    coder = Item(id="c", family="coder", input={}, expected={"pytest_pass": True})
    assert needs_retry(coder, {"error": "TimeoutError: x"})
    assert needs_retry(coder, {"_task": record(state="failed")})
    assert not needs_retry(coder, {"_task": record(state="completed")})
    planted = Item(id="p", family="testing", input={}, expected={"verdict": "fail"})  # a planted bug SHOULD end failed
    assert not needs_retry(planted, {"_task": record(state="failed")})
    assert needs_retry(planted, {"_task": record(state="completed")})
