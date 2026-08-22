"""Langfuse tracing for the orchestrator (SDK v4, OpenTelemetry-based).

Everything here is a no-op when LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are not
set (tests, local dry runs). With keys:
  * `setup()` creates the Langfuse client once and instruments httpx so the A2A
    call carries W3C `traceparent` — the kagent controller forwards it to the
    agent pod, so orchestrator, controller and agent spans can share one trace.
  * `task_trace()` opens the root observation of a task's trace.
  * `agent_observation()` nests one observation per agent invocation.
  * `record_events()` turns A2A events into generations (with token usage) and
    tool observations.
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
    """Initialise Langfuse + httpx instrumentation once. Returns True when tracing is on."""
    global _setup_done
    if _setup_done:
        return configured()
    _setup_done = True
    if not configured():
        log.info("tracing disabled (no LANGFUSE_* keys)")
        return False
    from langfuse import get_client

    get_client()  # registers the (global) tracer provider
    try:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument()
        log.info("tracing enabled → %s (httpx instrumented for trace propagation)", os.environ.get("LANGFUSE_BASE_URL"))
    except Exception as exc:  # pragma: no cover - optional dependency problems
        log.warning("httpx instrumentation unavailable: %s", exc)
    return True


@contextmanager
def task_trace(name: str, *, tags: list[str], metadata: dict[str, Any]) -> Iterator[Any]:
    """Root observation of a task trace (yields the observation or None when disabled)."""
    if not configured():
        yield None
        return
    from langfuse import get_client, propagate_attributes

    lf = get_client()
    with propagate_attributes(trace_name=name, tags=tags, metadata={k: str(v) for k, v in metadata.items()}):
        with lf.start_as_current_observation(as_type="agent", name=name) as root:
            yield root


def agent_observation(agent: str):
    """Child observation wrapping one agent invocation."""
    if not configured():
        return nullcontext(None)
    from langfuse import get_client

    return get_client().start_as_current_observation(as_type="agent", name=agent)


def record_events(events: list[dict[str, Any]], model: str) -> None:
    """Create child observations from A2A events (generation per model turn, tool per call)."""
    if not configured():
        return
    from langfuse import get_client

    lf = get_client()
    for e in events:
        if e["type"] == "llm":
            name = f"llm-turn #{e['turn']}" + (" (final)" if e["text"] and not e["calls"] else "")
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
    project = os.environ.get("LANGFUSE_PROJECT_ID", "asdlc")
    return f"{base.rstrip('/')}/project/{project}/traces/{trace_id}" if base else None


def flush() -> None:
    if not configured():
        return
    from langfuse import get_client

    get_client().flush()
