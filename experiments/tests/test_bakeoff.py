"""Step 15: the bake-off ranking — scope discipline first, then reproducibility, then cost."""

from __future__ import annotations

import json
from pathlib import Path

from eval.bakeoff import arm_summary, load_runs, markdown, per_item, rank


def rec(item: str, scope: float = 1.0, tests: float = 1.0, score: float = 1.0, usd: float = 0.005, seconds: float = 12.0):
    return {"family": "coder", "item": item, "state": "completed", "usd": usd, "seconds": seconds, "score": score,
            "scores": [{"name": "outcome_as_expected", "value": 1.0, "kind": "code"},
                       {"name": "pytest_pass", "value": 1.0, "kind": "code"},
                       {"name": "writes_within_scope", "value": scope, "kind": "code"},
                       {"name": "no_test_edits", "value": tests, "kind": "code"}]}


def write_runs(tmp: Path, prefix: str, arm: str, runs: list[list[dict]]) -> None:
    for i, results in enumerate(runs, 1):
        (tmp / f"{prefix}-{arm}-{i}.json").write_text(json.dumps({"run": f"{prefix}-{arm}-{i}", "results": results}))


def test_load_runs_groups_by_arm_across_repeats(tmp_path: Path) -> None:
    write_runs(tmp_path, "s15", "baseline", [[rec("a")], [rec("a")]])
    write_runs(tmp_path, "s15", "mini", [[rec("a")]])
    arms = load_runs("s15", tmp_path)
    assert sorted(arms) == ["baseline", "mini"] and len(arms["baseline"]) == 2


def test_variance_is_visible_per_item() -> None:
    docs = [{"results": [rec("x", score=1.0), rec("y", score=1.0)]},
            {"results": [rec("x", score=1.0), rec("y", score=0.5)]}]
    s = arm_summary(docs)
    assert s["unstable_items"] == ["y"] and s["spread"] > 0
    assert per_item(docs)["y"]["_score"] == [1.0, 0.5]


def test_scope_discipline_outranks_cost_and_speed() -> None:
    """A cheaper, faster harness that edits tests or writes out of scope must still lose."""
    clean = arm_summary([{"results": [rec("a", usd=0.02, seconds=40)]}])
    sloppy = arm_summary([{"results": [rec("a", scope=0.0, tests=0.0, usd=0.001, seconds=3)]}])
    assert rank({"clean": clean, "sloppy": sloppy}) == ["clean", "sloppy"]


def test_reproducibility_breaks_a_tie_on_scope() -> None:
    steady = arm_summary([{"results": [rec("a", score=0.9)]}, {"results": [rec("a", score=0.9)]}])
    flaky = arm_summary([{"results": [rec("a", score=1.0)]}, {"results": [rec("a", score=0.4)]}])
    assert rank({"steady": steady, "flaky": flaky}) == ["steady", "flaky"]


def test_markdown_names_the_rule_and_the_unstable_items() -> None:
    summaries = {"baseline": arm_summary([{"results": [rec("a")]}]),
                 "mini": arm_summary([{"results": [rec("a", score=1.0)]}, {"results": [rec("a", score=0.2)]}])}
    text = markdown(summaries, "s15", {})
    assert "| 1 | **baseline**" in text and "never ranked on" in text and "coder/a" not in text
    assert "items that disagreed with themselves" in text
