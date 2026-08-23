"""Run-to-run diff (step 12): what changed between two evaluation runs, item by item — the text the CI gate posts on a PR.

    uv run python -m eval.diff baseline-1 step11-clones-2      # markdown on stdout; exit 1 when B regressed vs. A
    uv run python -m eval.diff step11-clones-2                  # A = the baseline named in thresholds.yaml

A *regression* is an item whose mean score dropped by REGRESSION_DROP or more, a deterministic check that flipped from 1 to 0
(the mean can hide it when the judge score rose), an item that errored in B but not in A, or an item whose cost rose by more
than COST_UP (relative) — each reported with its reason. The threshold check (`eval.report`)
decides pass/fail for the gate; the diff is what a reviewer reads to see *which* item moved and why. Items present in only
one run are listed as new / dropped and never count as regressions.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .report import RUNS_DIR, load_thresholds

REGRESSION_DROP = 0.10   # absolute drop of an item's mean score
COST_UP = 0.50           # relative cost increase (50 %) on items that cost at least COST_FLOOR in A
COST_FLOOR = 0.01        # USD — below this a "+50 %" is noise


def load_run(name: str, runs_dir: Path | None = None) -> dict[str, Any]:
    path = Path(name) if name.endswith(".json") else (runs_dir or RUNS_DIR) / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(f"no run report {path}")
    return json.loads(path.read_text())


def baseline_name(thresholds: dict[str, Any] | None = None) -> str | None:
    t = thresholds if thresholds is not None else load_thresholds()
    return t.get("baseline") or None


def _items(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f"{r['family']}/{r['item']}": r for r in doc.get("results") or []}


def _delta(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round(b - a, 3)


def diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Structured diff of two run documents (as written by eval.report.write)."""
    families: list[dict[str, Any]] = []
    # a partial run (one family, a tag) is compared on what it covers; families only in A are counted, not tabled
    for fam in sorted(set(b.get("summary") or {}) or set(a.get("summary") or {})):
        sa, sb = (a.get("summary") or {}).get(fam) or {}, (b.get("summary") or {}).get(fam) or {}
        usd_a = sum((r.get("usd") or 0.0) for r in a.get("results") or [] if r["family"] == fam)
        usd_b = sum((r.get("usd") or 0.0) for r in b.get("results") or [] if r["family"] == fam)
        families.append({"family": fam, "items_a": sa.get("items"), "items_b": sb.get("items"), "errors_a": sa.get("errors"), "errors_b": sb.get("errors"),
                         "code_a": sa.get("code"), "code_b": sb.get("code"), "code_delta": _delta(sa.get("code"), sb.get("code")),
                         "judge_a": sa.get("judge"), "judge_b": sb.get("judge"), "judge_delta": _delta(sa.get("judge"), sb.get("judge")),
                         "completed_a": sa.get("completed"), "completed_b": sb.get("completed"), "completed_delta": _delta(sa.get("completed"), sb.get("completed")),
                         "usd_a": round(usd_a, 4) if sa else None, "usd_b": round(usd_b, 4) if sb else None})
    ia, ib = _items(a), _items(b)
    items: list[dict[str, Any]] = []
    regressions: list[dict[str, Any]] = []
    for key in sorted(set(ia) | set(ib)):
        ra, rb = ia.get(key), ib.get(key)
        if ra is None or rb is None:
            items.append({"item": key, "status": "new" if ra is None else "dropped", "score_a": (ra or {}).get("score"), "score_b": (rb or {}).get("score")})
            continue
        row: dict[str, Any] = {"item": key, "status": "same", "score_a": ra.get("score"), "score_b": rb.get("score"),
                               "delta": _delta(ra.get("score"), rb.get("score")), "usd_a": ra.get("usd"), "usd_b": rb.get("usd"),
                               "state_a": ra.get("state"), "state_b": rb.get("state"), "error_b": rb.get("error")}
        reasons: list[str] = []
        if rb.get("error") and not ra.get("error"):
            reasons.append(f"errored: {str(rb['error'])[:80]}")
        if row["delta"] is not None and row["delta"] <= -REGRESSION_DROP:
            worse = [s["name"] for s in rb.get("scores") or [] if s["value"] < next((t["value"] for t in ra.get("scores") or [] if t["name"] == s["name"]), 1.0)]
            reasons.append(f"score {row['score_a']:.2f} → {row['score_b']:.2f}" + (f" ({', '.join(worse[:4])})" if worse else ""))
        before = {s["name"]: s["value"] for s in ra.get("scores") or [] if s.get("kind") == "code"}
        flipped = [s["name"] for s in rb.get("scores") or [] if s.get("kind") == "code" and s["value"] == 0 and before.get(s["name"]) == 1]
        if flipped:
            reasons.append("check flipped 1 → 0: " + ", ".join(flipped))
        ua, ub = ra.get("usd"), rb.get("usd")
        if ua is not None and ub is not None and ua >= COST_FLOOR and ub > ua * (1 + COST_UP):
            reasons.append(f"cost ${ua:.3f} → ${ub:.3f} (+{(ub / ua - 1) * 100:.0f} %)")
        if reasons:
            row["status"] = "regression"
            row["reason"] = "; ".join(reasons)
            regressions.append(row)
        elif row["delta"] is not None and row["delta"] >= REGRESSION_DROP:
            row["status"] = "improved"
        items.append(row)
    return {"a": a.get("run"), "b": b.get("run"), "families": families, "items": items, "regressions": regressions,
            "new": [i["item"] for i in items if i["status"] == "new"], "dropped": [i["item"] for i in items if i["status"] == "dropped"],
            "ok": not regressions}


def _f(v: float | None, digits: int = 3) -> str:
    return "—" if v is None else f"{v:.{digits}f}"


def _d(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:+.3f}" if v else "±0"


def markdown(d: dict[str, Any]) -> str:
    verdict = "no regressions" if d["ok"] else f"{len(d['regressions'])} regression(s)"
    out = [f"### Diff `{d['a']}` → `{d['b']}` — {verdict}", "",
           "| family | items | code | Δ | judge | Δ | completed | Δ | cost |", "|---|---|---|---|---|---|---|---|---|"]
    for f in d["families"]:
        out.append(f"| {f['family']} | {f['items_a'] or 0} → {f['items_b'] or 0} | {_f(f['code_a'])} → {_f(f['code_b'])} | {_d(f['code_delta'])} "
                   f"| {_f(f['judge_a'])} → {_f(f['judge_b'])} | {_d(f['judge_delta'])} | {_f(f['completed_a'])} → {_f(f['completed_b'])} | {_d(f['completed_delta'])} "
                   f"| ${_f(f['usd_a'], 3)} → ${_f(f['usd_b'], 3)} |")
    if d["regressions"]:
        out += ["", "**Regressions**", "", "| item | score | cost | why |", "|---|---|---|---|"]
        for r in d["regressions"]:
            out.append(f"| {r['item']} | {_f(r['score_a'], 2)} → {_f(r['score_b'], 2)} | ${_f(r['usd_a'])} → ${_f(r['usd_b'])} | {r.get('reason', '')} |")
    moved = [i for i in d["items"] if i["status"] == "improved"]
    if moved:
        out += ["", "Improved: " + ", ".join(f"{i['item']} ({_f(i['score_a'], 2)} → {_f(i['score_b'], 2)})" for i in moved)]
    if d["new"]:
        out += ["", "New in B: " + ", ".join(d["new"])]
    if d["dropped"]:
        per_family: dict[str, int] = {}
        for key in d["dropped"]:
            per_family[key.split("/", 1)[0]] = per_family.get(key.split("/", 1)[0], 0) + 1
        out += ["", f"Not in B: {len(d['dropped'])} item(s) of A (" + ", ".join(f"{k} {v}" for k, v in sorted(per_family.items())) + ")"
                + (" — a partial run; the families above are the ones B covers" if len(d["families"]) < len(per_family) + len(d["families"]) else "")]
    out += ["", f"<sub>regression = score −{REGRESSION_DROP:.2f} or more, a check flipped 1 → 0, a new error, or cost +{COST_UP * 100:.0f} % on items ≥ ${COST_FLOOR:.2f}; "
                "the threshold check decides the gate, this is what moved.</sub>"]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args or len(args) > 2:
        print("usage: python -m eval.diff [A] B   (A defaults to thresholds.yaml: baseline)", file=sys.stderr)
        return 2
    if len(args) == 1:
        base = baseline_name()
        if not base:
            print("no baseline in thresholds.yaml — pass A explicitly", file=sys.stderr)
            return 2
        args = [base, args[0]]
    try:
        d = diff(load_run(args[0]), load_run(args[1]))
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(markdown(d), end="")
    return 0 if d["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
