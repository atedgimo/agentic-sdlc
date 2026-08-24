"""Langfuse tracing for the orchestrator (SDK v4, OpenTelemetry-based).

Everything here is a no-op when LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are not set.
With keys:
  * `setup()` creates the Langfuse client once and instruments httpx so the A2A call
    carries W3C `traceparent` (the kagent controller forwards it to the agent pod).
  * `task_trace()` opens the root observation of a task's trace — or, when the task
    already has one (pausable engine: one advance per attempt), attaches to it via
    trace_context so the whole feature stays one trace.
  * `agent_observation()` nests one observation per agent invocation.
  * `record_events()` turns A2A events into generations (with token usage) and tools.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager, nullcontext
from typing import Any, Iterator

log = logging.getLogger(__name__)
_setup_done = False


def configured() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def setup() -> bool:
    global _setup_done
    if _setup_done:
        return configured()
    _setup_done = True
    if not configured():
        log.info("tracing disabled (no LANGFUSE_* keys)")
        return False
    from langfuse import get_client

    get_client()
    try:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument()
        log.info("tracing enabled → %s (httpx instrumented for trace propagation)", os.environ.get("LANGFUSE_BASE_URL"))
    except Exception as exc:  # pragma: no cover
        log.warning("httpx instrumentation unavailable: %s", exc)
    return True


@contextmanager
def task_trace(name: str, *, tags: list[str], metadata: dict[str, Any],
               trace_id: str | None = None, parent_span_id: str | None = None) -> Iterator[Any]:
    """Root (or attached) observation of a task trace; yields the observation or None when disabled."""
    if not configured():
        yield None
        return
    from langfuse import get_client, propagate_attributes

    lf = get_client()
    kwargs: dict[str, Any] = {}
    if trace_id:
        kwargs["trace_context"] = {"trace_id": trace_id, **({"parent_span_id": parent_span_id} if parent_span_id else {})}
    with propagate_attributes(trace_name=name, tags=tags, metadata={k: str(v) for k, v in metadata.items()}):
        try:
            cm = lf.start_as_current_observation(as_type="agent", name=f"{name}:{metadata.get('step', '')}#{metadata.get('attempt', '')}" if trace_id else name, **kwargs)
        except TypeError:  # SDK without trace_context support
            cm = lf.start_as_current_observation(as_type="agent", name=name)
        with cm as root:
            yield root


def agent_observation(agent: str):
    if not configured():
        return nullcontext(None)
    from langfuse import get_client

    return get_client().start_as_current_observation(as_type="agent", name=agent)


def record_events(events: list[dict[str, Any]], model: str, agent: str | None = None) -> None:
    """One generation per LLM turn (with kagent's usage → Langfuse prices it) and one tool observation per call.
    Generation names carry the agent ("coder · llm-turn #2") so Langfuse metrics can be grouped by agent; the
    `llm-turn` substring is what cost.py filters on — it is OUR layer, the agent pods' own spans are not counted."""
    if not configured():
        return
    from langfuse import get_client

    lf = get_client()
    prefix = f"{agent} · " if agent else ""
    for e in events:
        if e["type"] == "llm":
            name = f"{prefix}llm-turn #{e['turn']}" + (" (final)" if e["text"] and not e["calls"] else "")
            with lf.start_as_current_observation(as_type="generation", name=name, model=model) as g:
                g.update(
                    input={"tool_calls_requested": [c["name"] for c in e["calls"]]} if e["calls"] else None,
                    output=e["text"] or {"function_calls": e["calls"]},
                    usage_details=e["usage"] or None,
                )
        elif e["type"] == "tool":
            with lf.start_as_current_observation(as_type="tool", name=e["name"]) as t:
                t.update(input=e["args"], output=e["response"])


def current_trace_id() -> str | None:
    if not configured():
        return None
    from langfuse import get_client

    return get_client().get_current_trace_id()


def trace_url(trace_id: str | None) -> str | None:
    if not trace_id:
        return None
    base = os.environ.get("LANGFUSE_PUBLIC_URL") or os.environ.get("LANGFUSE_BASE_URL", "")
    project = os.environ.get("LANGFUSE_PROJECT_ID") or os.environ.get("LANGFUSE_PROJECT", "asdlc")
    return f"{base.rstrip('/')}/project/{project}/traces/{trace_id}" if base else None


def flush() -> None:
    if not configured():
        return
    from langfuse import get_client

    get_client().flush()
