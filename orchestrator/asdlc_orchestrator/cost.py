"""Cost ticker source: Langfuse's own usage/cost data (no custom token ledger).

Langfuse 4 exposes aggregated metrics at GET /api/public/v2/metrics?query=<json>. We sum
`totalCost` over observations since a timestamp (the UI sends its local midnight), cached
for 30 s. Returns None when Langfuse is not configured or unreachable; DEMO_COST forces a
fixed value for the demo backend.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

import httpx

log = logging.getLogger(__name__)
_cache: dict[str, tuple[float, float | None]] = {}
CACHE_SECONDS = 30.0


def metrics_query(since: datetime, until: datetime | None = None) -> dict[str, Any]:
    until = until or datetime.now(timezone.utc)
    return {
        "view": "observations",
        "metrics": [{"measure": "totalCost", "aggregation": "sum"}, {"measure": "count", "aggregation": "count"}],
        "dimensions": [],
        "filters": [],
        "fromTimestamp": since.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "toTimestamp": until.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def configured() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY") and os.environ.get("LANGFUSE_BASE_URL"))


async def cost_since(since: datetime) -> tuple[float | None, str]:
    """(usd, source) — source is 'langfuse', 'demo' or 'unavailable'."""
    if os.environ.get("DEMO_COST"):
        return float(os.environ["DEMO_COST"]), "demo"
    if not configured():
        return None, "unavailable"
    key = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1], "langfuse"
    base = os.environ["LANGFUSE_BASE_URL"].rstrip("/")
    auth = (os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"])
    try:
        async with httpx.AsyncClient(timeout=10.0) as s:
            r = await s.get(f"{base}/api/public/v2/metrics", params={"query": json.dumps(metrics_query(since))}, auth=auth)
            r.raise_for_status()
            rows = r.json().get("data") or []
            usd = float((rows[0] or {}).get("sum_totalCost") or 0.0) if rows else 0.0
    except Exception as exc:
        log.warning("langfuse cost query failed: %s", exc)
        return None, "unavailable"
    _cache[key] = (time.time(), usd)
    return usd, "langfuse"
