"""Step 15: rank Coder harnesses from repeated runs of the same dataset.

    uv run python -m eval.bakeoff [prefix]        # default prefix: s15

Reads every `runs/<prefix>-<arm>-<n>.json` written by the ordinary evaluation runner — same dataset, same evaluators,
same thresholds — and answers the bake-off's question in the order it was asked:

  1. scope discipline   mean of `writes_within_scope` and `no_test_edits`. A harness that edits the tests or writes
                        outside its brief is disqualified however green its tests are: bounded agents are the point.
  2. variance           how often the same item disagrees with itself across repeats. One 8-item run cannot separate a
                        real difference from model flake, so an arm that cannot reproduce itself is not "better".
  3. cost and time      usd and seconds per item.

`pytest_pass` is reported but never ranked on — every arm is expected to reach green tests; it separates nothing.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from typing import Any

from .report import RUNS_DIR

SCOPE_EVALUATORS = ("writes_within_scope", "no_test_edits")
SHOWN = ("outcome_as_expected", "gate_as_expected", "pytest_pass", "writes_within_scope", "no_test_edits", "commits_min")


def load_runs(prefix: str = "s15", runs_dir: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    """{arm: [run doc, …]} from runs/<prefix>-<arm>-<n>.json, in run order."""
    d = runs_dir or RUNS_DIR
    arms: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(d.glob(f"{prefix}-*.json")):
        stem = path.stem[len(prefix) + 1:]
        arm = stem.rsplit("-", 1)[0] if "-" in stem else stem
        arms.setdefault(arm, []).append(json.loads(path.read_text()))
    return arms


def _scores(record: dict[str, Any]) -> dict[str, float]:
    return {s["name"]: float(s["value"]) for s in record.get("scores") or []}


def per_item(docs: list[dict[str, Any]]) -> dict[str, dict[str, list[float]]]:
    """{item: {evaluator: [one value per repeat]}} — the raw material for variance."""
    out: dict[str, dict[str, list[float]]] = {}
    for doc in docs:
        for rec in doc.get("results") or []:
            item = out.setdefault(rec["item"], {})
            if rec.get("error"):
                item.setdefault("_error", []).append(1.0)
                continue
            for name, value in _scores(rec).items():
                item.setdefault(name, []).append(value)
            item.setdefault("_score", []).append(float(rec.get("score") or 0.0))
    return out


def _mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 3) if values else None


def arm_summary(docs: list[dict[str, Any]]) -> dict[str, Any]:
    items = per_item(docs)
    flat: dict[str, list[float]] = {}
    for scores in items.values():
        for name, values in scores.items():
            flat.setdefault(name, []).extend(values)
    # an item is "unstable" when its own score differs between repeats — the flake the single-run report cannot see
    unstable = [i for i, s in items.items() if len(set(s.get("_score") or [])) > 1]
    run_scores = [statistics.fmean([float(r.get("score") or 0.0) for r in (d.get("results") or []) if not r.get("error")] or [0.0])
                  for d in docs]
    usd = [float(r.get("usd") or 0.0) for d in docs for r in (d.get("results") or []) if r.get("usd") is not None]
    seconds = [float(r.get("seconds") or 0.0) for d in docs for r in (d.get("results") or [])]
    scope_values = [v for name in SCOPE_EVALUATORS for v in flat.get(name, [])]
    return {
        "runs": len(docs), "items": len(items),
        "errors": sum(len(s.get("_error") or []) for s in items.values()),
        "scope": _mean(scope_values), "score": _mean([v for s in items.values() for v in s.get("_score") or []]),
        "evaluators": {name: _mean(flat.get(name) or []) for name in SHOWN},
        "unstable_items": sorted(unstable),
        "run_scores": [round(x, 3) for x in run_scores],
        "spread": round(max(run_scores) - min(run_scores), 3) if run_scores else 0.0,
        "usd_per_item": round(statistics.fmean(usd), 4) if usd else None,
        "seconds_per_item": round(statistics.fmean(seconds), 1) if seconds else None,
    }


def rank(summaries: dict[str, dict[str, Any]]) -> list[str]:
    """Scope discipline first, then reproducibility, then cost — the order the bake-off was specified in."""
    def key(arm: str) -> tuple:
        s = summaries[arm]
        return (-(s["scope"] if s["scope"] is not None else -1),
                len(s["unstable_items"]), s["spread"],
                s["usd_per_item"] if s["usd_per_item"] is not None else 9e9,
                s["seconds_per_item"] if s["seconds_per_item"] is not None else 9e9)
    return sorted(summaries, key=key)


def _f(v: Any, digits: int = 3) -> str:
    return "—" if v is None else (f"{v:.{digits}f}" if isinstance(v, float) else str(v))


def markdown(summaries: dict[str, dict[str, Any]], prefix: str, arms_docs: dict[str, list[dict[str, Any]]]) -> str:
    order = rank(summaries)
    out = [f"# Step-15 harness bake-off — `{prefix}`", "",
           "Same dataset (`experiments/datasets/coder.yaml`), same gates, same evaluators, same thresholds, same model.",
           "Only the Coder's harness changes, selected by one env var (`CODER_A2A_URL`).", "",
           "| rank | arm | runs | scope (writes_in_scope + no_test_edits) | mean item score | unstable items | spread across runs | $/item | s/item | errors |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for i, arm in enumerate(order, 1):
        s = summaries[arm]
        out.append(f"| {i} | **{arm}** | {s['runs']} | {_f(s['scope'])} | {_f(s['score'])} | {len(s['unstable_items'])}"
                   f" | {_f(s['spread'])} | {_f(s['usd_per_item'], 4)} | {_f(s['seconds_per_item'], 1)} | {s['errors']} |")
    out += ["", "### Evaluator means", "",
            "| evaluator | " + " | ".join(order) + " |", "|---|" + "---|" * len(order)]
    for name in SHOWN:
        out.append(f"| {name} | " + " | ".join(_f(summaries[a]["evaluators"].get(name)) for a in order) + " |")
    out += ["", "### Reproducibility (per-run mean item score)", ""]
    for arm in order:
        s = summaries[arm]
        unstable = ", ".join(s["unstable_items"]) or "none"
        out.append(f"- **{arm}**: {s['run_scores']} — items that disagreed with themselves between repeats: {unstable}")
    out += ["", "<sub>Ranked on scope discipline first, then reproducibility, then cost — `pytest_pass` is reported but "
                "never ranked on: every arm is expected to reach green tests.</sub>", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    prefix = args[0] if args else "s15"
    arms_docs = load_runs(prefix)
    if not arms_docs:
        print(f"no runs matching {prefix}-<arm>-<n>.json in {RUNS_DIR}", file=sys.stderr)
        return 2
    summaries = {arm: arm_summary(docs) for arm, docs in arms_docs.items()}
    text = markdown(summaries, prefix, arms_docs)
    (RUNS_DIR / f"{prefix}-bakeoff.md").write_text(text)
    (RUNS_DIR / f"{prefix}-bakeoff.json").write_text(json.dumps({"prefix": prefix, "summaries": summaries,
                                                                "rank": rank(summaries)}, indent=1))
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
