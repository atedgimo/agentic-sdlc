"""Run records: experiments/runs/<run>.json (+ .md) and the threshold check that the CI gate (step 12) relies on."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"
THRESHOLDS = Path(__file__).resolve().parent.parent / "thresholds.yaml"


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Per family: mean of code scores, mean of judge scores, item count, errors."""
    fam: dict[str, dict[str, Any]] = {}
    for r in results:
        f = fam.setdefault(r["family"], {"items": 0, "errors": 0, "code": [], "judge": [], "completed": []})
        f["items"] += 1
        if r.get("error"):
            f["errors"] += 1
            continue
        code = [s["value"] for s in r["scores"] if s["kind"] == "code"]
        judge = [s["value"] for s in r["scores"] if s["kind"] == "judge"]
        if code:
            f["code"].append(sum(code) / len(code))
        f["judge"].extend(judge)
        f["completed"].append(1.0 if r.get("state") == "completed" else 0.0)
    out = {}
    for name, f in fam.items():
        out[name] = {
            "items": f["items"], "errors": f["errors"],
            "code": round(sum(f["code"]) / len(f["code"]), 3) if f["code"] else None,
            "judge": round(sum(f["judge"]) / len(f["judge"]), 3) if f["judge"] else None,
            "completed": round(sum(f["completed"]) / len(f["completed"]), 3) if f["completed"] else None,
        }
    return out


def check(summary: dict[str, Any], thresholds: dict[str, Any] | None = None) -> tuple[bool, list[str]]:
    thresholds = thresholds if thresholds is not None else load_thresholds()
    lines: list[str] = []
    ok = True
    for family, s in summary.items():
        t = {**(thresholds.get("default") or {}), **(thresholds.get(family) or {})}
        for metric in ("code", "judge", "completed"):
            if metric in t and s.get(metric) is not None:
                passed = s[metric] >= t[metric]
                ok = ok and passed
                lines.append(f"{'PASS' if passed else 'FAIL'}  {family:<10} {metric:<9} {s[metric]:.3f} ≥ {t[metric]:.2f}")
        if s.get("errors"):
            ok = False
            lines.append(f"FAIL  {family:<10} errors    {s['errors']} item(s) did not run")
    return ok, lines


def load_thresholds(path: Path | None = None) -> dict[str, Any]:
    p = path or THRESHOLDS
    return yaml.safe_load(p.read_text()) if p.exists() else {}


def write(run: str, target: str, results: list[dict[str, Any]], started: datetime, langfuse_url: str | None) -> tuple[Path, dict[str, Any]]:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    summary = aggregate(results)
    ok, lines = check(summary)
    doc = {"run": run, "target": target, "started": started.isoformat(), "finished": datetime.now(timezone.utc).isoformat(),
           "summary": summary, "thresholds_ok": ok, "threshold_lines": lines, "results": results, "langfuse_url": langfuse_url}
    path = RUNS_DIR / f"{run}.json"
    path.write_text(json.dumps(doc, indent=1))
    (RUNS_DIR / f"{run}.md").write_text(markdown(doc))
    return path, doc


def markdown(doc: dict[str, Any]) -> str:
    out = [f"# Evaluation run `{doc['run']}` — target {doc['target']} — {'PASS' if doc['thresholds_ok'] else 'FAIL'}", "",
           f"started {doc['started']} · finished {doc['finished']}", "", "| family | items | errors | code | judge | completed |", "|---|---|---|---|---|---|"]
    for name, s in doc["summary"].items():
        out.append(f"| {name} | {s['items']} | {s['errors']} | {_f(s['code'])} | {_f(s['judge'])} | {_f(s['completed'])} |")
    out += ["", "```", *doc["threshold_lines"], "```", "", "| item | state | scores | trace |", "|---|---|---|---|"]
    for r in doc["results"]:
        if r.get("error"):
            out.append(f"| {r['family']}/{r['item']} | error | {r['error'][:80]} | |")
            continue
        scores = " · ".join(f"{s['name']} {s['value']:.2f}" for s in r["scores"])
        state = str(r.get("state")) + (f" (retried ×{r['retried']}: first {r.get('first_try', {}).get('state')})" if r.get("retried") else "")
        out.append(f"| {r['family']}/{r['item']} | {state} | {scores} | {r.get('trace_url') or ''} |")
    return "\n".join(out) + "\n"


def _f(v: float | None) -> str:
    return "—" if v is None else f"{v:.3f}"


def main(argv: list[str] | None = None) -> int:
    """`python -m eval.report [RUN]` — print a run's table, re-checked against the CURRENT thresholds; exit 1 when below."""
    import sys

    args = argv if argv is not None else sys.argv[1:]
    runs = sorted(RUNS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime)
    path = RUNS_DIR / f"{args[0]}.json" if args else (runs[-1] if runs else None)
    if path is None or not path.exists():
        print("no run report found" if path is None else f"no report {path}", file=sys.stderr)
        return 2
    doc = json.loads(path.read_text())
    ok, lines = check(doc["summary"])
    doc["thresholds_ok"], doc["threshold_lines"] = ok, lines
    print(markdown(doc))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
