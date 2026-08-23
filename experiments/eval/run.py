"""Run evaluation items through the orchestrator and score them.

    uv run python -m eval.run --family all --target cluster --run baseline-1
    uv run python -m eval.run --family testing --target demo --judge fake     # free, against the demo backend
    uv run python -m eval.datasets_sync                                     # (see datasets.py) push YAML → Langfuse

Env (cluster target): ORCH_URL (http://<vm-ip>:30084), LANGFUSE_* (scores on traces, best-effort), VERTEX_* (the judge).
Since step 11 every item runs on its own clone of the target repository (seeded by the orchestrator from the item's
`setup.files`), so items of every family run concurrently and nothing is pushed.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any

from .datasets import FAMILIES, Item, load_all
from .evaluators import Score, evaluate
from .harness import Orchestrator
from .judge import FakeJudge, Judge, VertexJudge
from .report import write


async def run_item(orch: Orchestrator, item: Item, run: str, timeout: float) -> dict[str, Any]:
    """Start and wait for one item's task (its setup files ride in the spec); scoring happens later, once, with the costs."""
    rec: dict[str, Any] = {"family": item.family, "item": item.id, "tags": item.tags}
    t0 = time.monotonic()
    try:
        task_id = await orch.start(item, run)
        rec["task_id"] = task_id
        task = await orch.wait(task_id, timeout=timeout)
        rec["state"] = task["state"]
        rec["branch"] = task.get("branch")
        rec["trace_id"] = task.get("trace_id")
        rec["trace_url"] = (task.get("attempts") or [{}])[-1].get("trace_url") if task.get("attempts") else None
        rec["_task"] = task
    except Exception as exc:
        rec["error"] = f"{type(exc).__name__}: {exc}"
    rec["seconds"] = round(time.monotonic() - t0, 1)
    return rec


def needs_retry(item: Item, rec: dict[str, Any]) -> bool:
    """An item worth re-running: it errored, or its task ended in a state the item did not expect (the first evaluator)."""
    if rec.get("error"):
        return True
    task = rec.get("_task")
    if not task:
        return False
    first = evaluate(item, task)[0]
    return first.name == "outcome_as_expected" and first.value < 1


def _pass_without_feedback(task: dict[str, Any], item: Item) -> bool:
    """The Testing agent passed the work as the item expected and (rightly) gave no feedback."""
    a = (task.get("attempts") or [{}])[-1] or {}
    v = a.get("verdict") or {}
    return (str(item.expected.get("verdict", "")).lower() == "pass" and str(v.get("verdict", "")).lower() == "pass"
            and not str(v.get("feedback_for_coder") or "").strip() and not v.get("failures"))


async def score_all(orch: Orchestrator, judge: Judge | None, items: dict[str, Item], results: list[dict[str, Any]], concurrency: int) -> None:
    """Evaluators + judge over every finished record, after one per-trace cost fetch (Langfuse ingests with a lag)."""
    await asyncio.sleep(5)
    costs = await orch.strip_costs()
    sem = asyncio.Semaphore(max(1, concurrency))

    async def one(rec: dict[str, Any]) -> None:
        if rec.get("error"):
            return
        item = items[f"{rec['family']}/{rec['item']}"]
        task = rec.pop("_task")
        usd = (costs.get(task.get("trace_id") or "") or {}).get("usd")
        rec["usd"] = usd
        scores = evaluate(item, task, usd)
        if judge is not None and item.judge:
            if item.judge == "feedback_actionable" and _pass_without_feedback(task, item):
                # nothing to judge: a correct pass verdict has no feedback by design (the judge scored such items 0 once)
                scores.append(Score("judge:feedback_actionable", 1.0, "pass verdict as expected, no feedback to grade", kind="judge"))
            else:
                async with sem:
                    scores.append(await judge.score(item, task))
        rec["scores"] = [s.__dict__ for s in scores]
        rec["score"] = round(sum(s.value for s in scores) / len(scores), 3) if scores else None

    await asyncio.gather(*(one(r) for r in results))


def push_scores(results: list[dict[str, Any]], run: str) -> int:
    """Best-effort: attach the scores to each item's trace in Langfuse (events-only deployments may refuse)."""
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        return 0
    try:
        from langfuse import Langfuse

        lf = Langfuse()
        n = 0
        for r in results:
            if r.get("error") or not r.get("trace_id"):
                continue
            for s in r["scores"]:
                lf.create_score(trace_id=r["trace_id"], name=s["name"], value=float(s["value"]), comment=s.get("comment") or None,
                                data_type="NUMERIC", metadata={"run": run, "item": r["item"], "family": r["family"]})
                n += 1
        lf.flush()
        return n
    except Exception as exc:  # the report is the record of truth; Langfuse scores are a convenience
        print(f"scores not pushed to Langfuse: {exc}", file=sys.stderr)
        return 0


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--family", default="all", help="all | " + " | ".join(FAMILIES) + " (comma-separated allowed)")
    ap.add_argument("--target", choices=["cluster", "demo"], default="cluster")
    ap.add_argument("--run", default=None, help="run name (default: <target>-<timestamp>)")
    ap.add_argument("--judge", choices=["vertex", "fake", "none"], default=None, help="default: vertex on the cluster, fake on the demo")
    ap.add_argument("--orchestrator", default=None, help="base URL (default: ORCH_URL, or http://127.0.0.1:8080 for the demo)")
    ap.add_argument("--limit", type=int, default=None, help="first N items per family")
    ap.add_argument("--tag", default=None, help="only items with this tag (e.g. regression)")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=600.0, help="seconds per item")
    ap.add_argument("--retry-failed", type=int, default=0, help="re-run items whose outcome was not as expected up to N times (model flakiness, not a score retry)")
    ap.add_argument("--dry-run", action="store_true", help="list the items and the task specs, run nothing")
    args = ap.parse_args(argv)

    families = list(FAMILIES) if args.family == "all" else [f.strip() for f in args.family.split(",")]
    items = load_all(families)
    if args.tag:
        items = [i for i in items if args.tag in i.tags]
    if args.limit:
        kept: list[Item] = []
        for f in families:
            kept.extend([i for i in items if i.family == f][: args.limit])
        items = kept
    run = args.run or f"{args.target}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    base = args.orchestrator or os.environ.get("ORCH_URL") or ("http://127.0.0.1:8080" if args.target == "demo" else None)
    if not base:
        print("ORCH_URL (or --orchestrator) is required for the cluster target", file=sys.stderr)
        return 2
    if args.dry_run:
        from .harness import task_spec

        for it in items:
            route, q, body = task_spec(it, run)
            print(f"{it.family:<9} {it.id:<40} {route} {q} keys={sorted(body)}")
        print(f"{len(items)} item(s), run {run}, target {args.target} ({base})")
        return 0

    judge_kind = args.judge or ("fake" if args.target == "demo" else "vertex")
    judge: Judge | None = None if judge_kind == "none" else (FakeJudge() if judge_kind == "fake" else VertexJudge())
    orch = Orchestrator(base)
    health = await orch.healthy()
    print(f"run {run} · target {args.target} ({base}, {health.get('repository')}) · {len(items)} item(s) · judge {judge_kind}")
    sem = asyncio.Semaphore(max(1, args.concurrency))
    started = datetime.now(timezone.utc)

    async def guarded(it: Item) -> dict[str, Any]:
        async with sem:
            rec = await run_item(orch, it, run, args.timeout)
            flag = "ERR " if rec.get("error") else "ok  "
            print(f"  {flag}  {it.family}/{it.id:<38} {rec.get('state', '-'):<10} {rec['seconds']:>6.1f}s  {rec.get('error', '')[:80]}")
            return rec

    results = await asyncio.gather(*(guarded(it) for it in items))
    by_key = {f"{i.family}/{i.id}": i for i in items}
    for attempt in range(args.retry_failed):
        todo = [i for i, rec in enumerate(results) if needs_retry(by_key[f"{rec['family']}/{rec['item']}"], rec)]
        if not todo:
            break
        print(f"  ↻ re-running {len(todo)} item(s) whose outcome was not as expected (retry {attempt + 1}/{args.retry_failed})")
        again = await asyncio.gather(*(guarded(items[[f"{x.family}/{x.id}" for x in items].index(f"{results[i]['family']}/{results[i]['item']}")]) for i in todo))
        for i, rec in zip(todo, again):
            first = results[i]
            rec["retried"] = first.get("retried", 0) + 1
            rec["first_try"] = {"state": first.get("state"), "task_id": first.get("task_id"), "trace_url": first.get("trace_url"), "error": first.get("error")}
            results[i] = rec
    await score_all(orch, judge, {f"{i.family}/{i.id}": i for i in items}, results, args.concurrency)
    for rec in results:
        if not rec.get("error"):
            print(f"  {rec.get('score', 0):.2f}  {rec['family']}/{rec['item']:<38} " + " · ".join(f"{s['name']} {s['value']:.2f}" for s in rec['scores'] if s['value'] < 1))
    await orch.close()
    pushed = push_scores(results, run) if args.target == "cluster" else 0  # demo traces do not exist in Langfuse
    path, doc = write(run, args.target, results, started, os.environ.get("LANGFUSE_PUBLIC_URL") or os.environ.get("LANGFUSE_BASE_URL"))
    print()
    print("\n".join(doc["threshold_lines"]) or "no thresholds configured")
    verdict = "PASS" if doc["thresholds_ok"] else "FAIL"
    if args.target == "demo":
        print(f"\nreport: {path}  → thresholds {verdict} (informational on the demo target: the canned agents are not the agents under test)")
        return 0
    errors = sum(1 for r in results if r.get("error"))
    if args.tag or args.limit:  # a subset: family means over 1–2 items are noise — compare item by item (eval.diff) instead
        print(f"\nreport: {path}  ({pushed} score(s) pushed to Langfuse)  → thresholds {verdict} (informational on a partial run: "
              f"judge it with `make eval-diff B={run}`; {errors} error(s))")
        return 1 if errors else 0
    print(f"\nreport: {path}  ({pushed} score(s) pushed to Langfuse)  → {verdict}")
    return 0 if doc["thresholds_ok"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
