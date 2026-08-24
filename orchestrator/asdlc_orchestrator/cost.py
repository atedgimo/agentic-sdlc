"""Cost figures = Langfuse's own cost data (no ledger of our own), restricted to ONE instrumentation layer.

Every LLM call is reported by four layers — the agent pod's google-genai / ADK / kagent spans (`generate_content …`,
`gemini.generate_content`, `call_llm`) and our own `llm-turn` generations (recorded from kagent's usage metadata).
Summing them all overcounts ~4×. Everything here filters `name contains "llm-turn"`: OUR layer, which also carries the
agent in its name and lives under each task's trace, so cost can be attributed per strip / agent / attempt.

    GET /cost?since=             the ticker (unchanged shape)
    GET /cost/strips             {trace_id: {usd, tokens}} for the fleet rows
    GET /cost/summary?range=     the Cost page (KPIs, by agent first pass vs retries, daily, by model, top strips)
"""

from __future__ import annotations

import json
import logging
import os
import statistics
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

import httpx

from .models import Task

log = logging.getLogger(__name__)
CACHE_SECONDS = 30.0
LAYER_FILTER = {"column": "name", "operator": "contains", "value": "llm-turn", "type": "string"}


def env_filter() -> dict[str, Any]:
    """Step 13: two environments share one Langfuse project — every query sees only its own `environment`
    (LANGFUSE_TRACING_ENVIRONMENT; unset = "default", which also covers all pre-step-13 traces)."""
    env = os.environ.get("LANGFUSE_TRACING_ENVIRONMENT") or "default"
    return {"column": "environment", "operator": "any of", "value": [env], "type": "stringOptions"}
DEMO_PRICE_PER_TOKEN = 2e-5  # the demo backend has no Langfuse: a flat synthetic price keeps the screens consistent
_cache: dict[str, tuple[float, Any]] = {}


def configured() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY") and os.environ.get("LANGFUSE_BASE_URL"))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def metrics_query(since: datetime, until: datetime | None = None, *, metrics: list[dict[str, str]] | None = None,
                  dimensions: list[dict[str, str]] | None = None, filters: list[dict[str, Any]] | None = None,
                  **extra: Any) -> dict[str, Any]:
    until = until or datetime.now(timezone.utc)
    q: dict[str, Any] = {
        "view": "observations",
        "metrics": metrics or [{"measure": "totalCost", "aggregation": "sum"}, {"measure": "count", "aggregation": "count"}],
        "dimensions": dimensions or [],
        "filters": [LAYER_FILTER, env_filter()] + (filters or []),
        "fromTimestamp": _iso(since),
        "toTimestamp": _iso(until),
    }
    q.update(extra)
    return q


async def _metrics(query: dict[str, Any]) -> list[dict[str, Any]]:
    """One metrics call; raises on any trouble (callers decide what 'unavailable' means)."""
    base = os.environ["LANGFUSE_BASE_URL"].rstrip("/")
    auth = (os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"])
    async with httpx.AsyncClient(timeout=15.0) as s:
        r = await s.get(f"{base}/api/public/v2/metrics", params={"query": json.dumps(query)}, auth=auth)
        r.raise_for_status()
        return list(r.json().get("data") or [])


Metrics = Callable[[dict[str, Any]], Awaitable[list[dict[str, Any]]]]


async def _cached(key: str, fn: Callable[[], Awaitable[Any]]) -> Any:
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = await fn()
    _cache[key] = (time.time(), value)
    return value


# ---- the ticker ----------------------------------------------------------------------------------
async def cost_since(since: datetime, metrics: Metrics = _metrics) -> tuple[float | None, str]:
    """(usd, source) — source is 'langfuse', 'demo' or 'unavailable'."""
    if os.environ.get("DEMO_COST"):
        return float(os.environ["DEMO_COST"]), "demo"
    if not configured():
        return None, "unavailable"
    key = "since:" + since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    try:
        rows = await _cached(key, lambda: metrics(metrics_query(since)))
    except Exception as exc:
        log.warning("langfuse cost query failed: %s", exc)
        return None, "unavailable"
    usd = float((rows[0] or {}).get("sum_totalCost") or 0.0) if rows else 0.0
    return usd, "langfuse"


# ---- per strip -----------------------------------------------------------------------------------
async def cost_by_trace(since: datetime, until: datetime | None = None, limit: int = 200, metrics: Metrics = _metrics) -> dict[str, dict[str, float]]:
    """{trace_id: {usd, tokens}} — Langfuse needs row_limit + orderBy for this high-cardinality dimension."""
    rows = await metrics(metrics_query(
        since, until,
        metrics=[{"measure": "totalCost", "aggregation": "sum"}, {"measure": "totalTokens", "aggregation": "sum"}],
        dimensions=[{"field": "traceId"}],
        orderBy=[{"field": "sum_totalCost", "direction": "desc"}], config={"row_limit": limit}))
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        tid = r.get("traceId")
        if tid:
            out[str(tid)] = {"usd": float(r.get("sum_totalCost") or 0.0), "tokens": float(r.get("sum_totalTokens") or 0.0)}
    return out


def range_bounds(range_: str, now: datetime | None = None, since: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or datetime.now(timezone.utc)
    if since is not None:
        return since, now
    if range_ == "7d":
        return (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0), now
    if range_ == "30d":
        return (now - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0), now
    return now.replace(hour=0, minute=0, second=0, microsecond=0), now


async def strips(tasks: list[Task], range_: str = "30d", metrics: Metrics = _metrics) -> tuple[dict[str, dict[str, float]], str]:
    """Per-strip cost keyed by trace id (the fleet joins on task.trace_id)."""
    if os.environ.get("DEMO_COST"):
        return {t.trace_id: _demo_trace_cost(t) for t in tasks if t.trace_id}, "demo"
    if not configured():
        return {}, "unavailable"
    since, until = range_bounds(range_)
    try:
        return await _cached(f"strips:{range_}", lambda: cost_by_trace(since, until, metrics=metrics)), "langfuse"
    except Exception as exc:
        log.warning("langfuse per-trace cost failed: %s", exc)
        return {}, "unavailable"


# ---- the Cost page -------------------------------------------------------------------------------
def _usage(task: Task) -> tuple[int, int]:
    i = sum(int((a.summary or {}).get("usage", {}).get("input", 0) or 0) for a in task.attempts)
    o = sum(int((a.summary or {}).get("usage", {}).get("output", 0) or 0) for a in task.attempts)
    return i, o


def _demo_trace_cost(task: Task) -> dict[str, float]:
    i, o = _usage(task)
    return {"usd": round((i + o) * DEMO_PRICE_PER_TOKEN, 6), "tokens": float(i + o)}


def attribute(task: Task, trace_cost: float) -> list[dict[str, Any]]:
    """Split a trace's Langfuse cost across the task's attempts by token share; mark retries
    (an attempt that is not the first of its (step, work_item))."""
    totals = [int((a.summary or {}).get("usage", {}).get("total", 0) or 0) for a in task.attempts]
    grand = sum(totals) or len(task.attempts) or 1
    seen: set[tuple[str, int | None]] = set()
    out = []
    for a, tok in zip(task.attempts, totals):
        key = (a.step, a.work_item)
        retry = key in seen
        seen.add(key)
        share = (tok / grand) if sum(totals) else (1 / len(task.attempts))
        out.append({"n": a.n, "agent": a.agent, "step": a.step, "retry": retry, "tokens": tok, "usd": trace_cost * share})
    return out


async def summary(tasks: list[Task], range_: str = "7d", since: datetime | None = None, metrics: Metrics = _metrics) -> dict[str, Any]:
    since_dt, until = range_bounds(range_, since=since)
    demo = bool(os.environ.get("DEMO_COST"))
    if not demo and not configured():
        return {"range": range_, "since": since_dt.isoformat(), "until": until.isoformat(), "source": "unavailable"}
    in_range = [t for t in tasks if t.created_at >= since_dt or t.updated_at >= since_dt]
    try:
        if demo:
            per_trace = {t.trace_id: _demo_trace_cost(t) for t in in_range if t.trace_id}
            total = sum(v["usd"] for v in per_trace.values())
            daily = [{"day": until.date().isoformat(), "usd": round(total, 6)}]
            by_model = [{"model": "gemini-2.5-flash (demo)", "usd": round(total, 6), "tokens": sum(v["tokens"] for v in per_trace.values())}]
            tool_calls: list[dict[str, Any]] = []
        else:
            per_trace, total_rows, daily_rows, model_rows = (
                await _cached(f"summary:{range_}:{since_dt.isoformat()}", lambda: _fetch_all(since_dt, until, metrics)))
            total = float((total_rows[0] or {}).get("sum_totalCost") or 0.0) if total_rows else 0.0
            daily = [{"day": str(r.get("time_dimension"))[:10], "usd": float(r.get("sum_totalCost") or 0.0)} for r in daily_rows]
            by_model = [{"model": r.get("providedModelName") or "unknown", "usd": float(r.get("sum_totalCost") or 0.0),
                         "tokens": float(r.get("sum_totalTokens") or 0.0)} for r in model_rows if r.get("providedModelName")]
            tool_calls = []
    except Exception as exc:
        log.warning("langfuse summary failed: %s", exc)
        return {"range": range_, "since": since_dt.isoformat(), "until": until.isoformat(), "source": "unavailable"}

    by_agent: dict[str, dict[str, float]] = {}
    attributed = 0.0
    retries_usd = 0.0
    top: list[dict[str, Any]] = []
    for t in in_range:
        tc = per_trace.get(t.trace_id or "")
        if not tc:
            continue
        parts = attribute(t, tc["usd"])
        for p in parts:
            row = by_agent.setdefault(p["agent"], {"first_pass": 0.0, "retries": 0.0, "total": 0.0})
            row["retries" if p["retry"] else "first_pass"] += p["usd"]
            row["total"] += p["usd"]
            attributed += p["usd"]
            if p["retry"]:
                retries_usd += p["usd"]
        i, o = _usage(t)
        top.append({"task_id": t.id, "goal": (t.spec.request.title if t.spec.request else t.spec.goal) or t.id, "state": str(t.state),
                    "attempts": len(t.attempts), "tokens": i + o, "usd": tc["usd"]})
    top.sort(key=lambda r: r["usd"], reverse=True)
    completed = [t for t in in_range if str(t.state) == "completed" and t.trace_id in per_trace]
    per_completed = (sum(per_trace[t.trace_id]["usd"] for t in completed) / len(completed)) if completed else None
    tok_in = sum(_usage(t)[0] for t in in_range)
    tok_out = sum(_usage(t)[1] for t in in_range)
    return {
        "range": range_, "since": since_dt.isoformat(), "until": until.isoformat(), "source": "demo" if demo else "langfuse",
        "total": round(total, 6), "attributed": round(attributed, 6),
        "per_completed_strip": None if per_completed is None else round(per_completed, 6),
        "retries_share": (retries_usd / attributed) if attributed else 0.0,
        "tokens": {"in": tok_in, "out": tok_out},
        "by_agent": [{"agent": k, **{kk: round(vv, 6) for kk, vv in v.items()}} for k, v in sorted(by_agent.items(), key=lambda kv: -kv[1]["total"])],
        "daily": daily, "by_model": by_model, "top_strips": top[:8], "tool_calls": tool_calls,
    }


async def _fetch_all(since: datetime, until: datetime, metrics: Metrics) -> tuple[dict[str, dict[str, float]], list, list, list]:
    per_trace = await cost_by_trace(since, until, metrics=metrics)
    total = await metrics(metrics_query(since, until))
    daily = await metrics(metrics_query(since, until, metrics=[{"measure": "totalCost", "aggregation": "sum"}], timeDimension={"granularity": "day"}))
    by_model = await metrics(metrics_query(
        since, until, metrics=[{"measure": "totalCost", "aggregation": "sum"}, {"measure": "totalTokens", "aggregation": "sum"}],
        dimensions=[{"field": "providedModelName"}]))
    return per_trace, total, daily, by_model


# ---- tool calls (Agents page) -------------------------------------------------------------------
async def tool_calls_since(since: datetime, metrics: Metrics = _metrics) -> list[dict[str, Any]]:
    """Calls per tool since `since` — the tool observations the orchestrator records (type TOOL)."""
    if os.environ.get("DEMO_COST") or not configured():
        return []
    try:
        rows = await _cached("tools:" + since.strftime("%Y-%m-%dT%H"), lambda: metrics({
            "view": "observations", "metrics": [{"measure": "count", "aggregation": "count"}],
            "dimensions": [{"field": "name"}],
            "filters": [{"column": "type", "operator": "=", "value": "TOOL", "type": "string"}, env_filter()],
            "fromTimestamp": _iso(since), "toTimestamp": _iso(datetime.now(timezone.utc))}))
    except Exception as exc:
        log.warning("langfuse tool-call query failed: %s", exc)
        return []
    return [{"tool": r.get("name"), "count": int(r.get("count_count") or 0)} for r in rows if r.get("name")]


def median_seconds(values: list[float]) -> float | None:
    return float(statistics.median(values)) if values else None
