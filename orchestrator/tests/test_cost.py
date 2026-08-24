"""Cost ticker source: Langfuse metrics query, cache and fallbacks."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from asdlc_orchestrator import cost


def test_metrics_query_shape():
    q = cost.metrics_query(datetime(2026, 8, 22, tzinfo=timezone.utc), datetime(2026, 8, 22, 12, tzinfo=timezone.utc))
    assert q["view"] == "observations"
    assert q["metrics"][0] == {"measure": "totalCost", "aggregation": "sum"}
    assert q["fromTimestamp"] == "2026-08-22T00:00:00Z" and q["toTimestamp"] == "2026-08-22T12:00:00Z"


async def test_cost_demo_and_unavailable(monkeypatch):
    monkeypatch.setenv("DEMO_COST", "0.0421")
    assert await cost.cost_since(datetime.now(timezone.utc)) == (0.0421, "demo")
    monkeypatch.delenv("DEMO_COST")
    for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    assert await cost.cost_since(datetime.now(timezone.utc)) == (None, "unavailable")


async def test_cost_queries_langfuse_and_caches(monkeypatch):
    monkeypatch.delenv("DEMO_COST", raising=False)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://lf/")
    cost._cache.clear()
    hits = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(request)
        assert request.url.path == "/api/public/v2/metrics" and request.headers["authorization"].startswith("Basic ")
        assert '"totalCost"' in request.url.params["query"]
        return httpx.Response(200, json={"data": [{"sum_totalCost": 0.0912, "count_count": 12}]})

    real = httpx.AsyncClient
    monkeypatch.setattr(cost.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    since = datetime(2026, 8, 22, tzinfo=timezone.utc)
    assert await cost.cost_since(since) == (0.0912, "langfuse")
    assert await cost.cost_since(since) == (0.0912, "langfuse")
    assert len(hits) == 1  # second call served from the 30 s cache

    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    cost._cache.clear()
    monkeypatch.setattr(cost.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(broken), **kw))
    assert await cost.cost_since(since) == (None, "unavailable")


def test_every_langfuse_query_is_scoped_to_this_environment(monkeypatch):
    """Step 13: two environments share one project — the environment filter must ride on every query."""
    from asdlc_orchestrator.cost import env_filter, metrics_query
    from datetime import datetime, timezone

    monkeypatch.delenv("LANGFUSE_TRACING_ENVIRONMENT", raising=False)
    q = metrics_query(datetime(2026, 8, 1, tzinfo=timezone.utc))
    assert {"column": "environment", "operator": "any of", "value": ["default"], "type": "stringOptions"} in q["filters"]
    monkeypatch.setenv("LANGFUSE_TRACING_ENVIRONMENT", "staging")
    assert env_filter()["value"] == ["staging"]
    assert env_filter() in metrics_query(datetime(2026, 8, 1, tzinfo=timezone.utc))["filters"]
