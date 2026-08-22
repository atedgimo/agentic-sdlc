#!/usr/bin/env python3
"""Run ONE Coder task through kagent's A2A endpoint and trace it in Langfuse.

    uv run python trace_coder.py                      # default task, default URLs
    uv run python trace_coder.py --task "..."         # another task
    uv run python trace_coder.py --fixture tests/fixtures/a2a_task.json   # replay a saved A2A result (no agent call)

What gets traced (outside-in view of the agent loop):
    trace "coder-task"                      ← @observe() around the whole call, input=task, output=final answer
      ├─ generation "llm-turn #1" …         ← one per model turn (usage from kagent_usage_metadata)
      ├─ tool "write_file" / "run_pytest" … ← one per tool call, input=args, output=tool response
      └─ generation "llm-turn #N" (final)   ← the Coder's report
The spans are created after the task finished (from the A2A history), so their
timestamps are not the real ones — the pod-side OpenTelemetry export (step 3,
`make langfuse-otel`) gives the real timing; this script gives structure + tokens.

Env (read from the repo's .env when not set): LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY,
LANGFUSE_BASE_URL (default http://<vm-ip>:30300 via Makefile), KAGENT_A2A_URL.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

DEFAULT_TASK = (
    "In sample-project, make all tests in tests/test_calc.py pass by editing calc.py only "
    "(do not touch the tests). Run the tests after each change. When they pass, commit with a "
    "clear message and report what you changed."
)
DEFAULT_A2A_URL = "http://192.168.252.3:30083/api/a2a/kagent/coder/"
REPO_ENV = Path(__file__).resolve().parent.parent / ".env"


# ---------------------------------------------------------------------------
# Pure mapping: A2A task → list of events (unit-tested, no network, no Langfuse)
# ---------------------------------------------------------------------------
def history_to_events(task: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn an A2A Task's `history` into an ordered list of events.

    Event shapes:
      {"type": "user",  "text": str}
      {"type": "llm",   "turn": int, "usage": {...} | None, "text": str | None,
                        "calls": [{"id", "name", "args"}]}
      {"type": "tool",  "id": str, "name": str, "args": dict, "response": Any}
    Tool responses are paired with their call by id (falling back to name order).
    """
    events: list[dict[str, Any]] = []
    pending: dict[str, dict[str, Any]] = {}
    turn = 0
    seen_user = False
    for msg in task.get("history", []):
        role = msg.get("role")
        parts = msg.get("parts", [])
        if role == "user":
            text = " ".join(p.get("text", "") for p in parts if p.get("kind") == "text").strip()
            if text and not seen_user:  # kagent echoes the user message twice
                events.append({"type": "user", "text": text})
                seen_user = True
            continue
        if role != "agent":
            continue
        meta = msg.get("metadata") or {}
        usage = _usage(meta.get("kagent_usage_metadata"))
        calls, responses, texts = [], [], []
        for p in parts:
            ktype = (p.get("metadata") or {}).get("kagent_type")
            if p.get("kind") == "data" and ktype == "function_call":
                d = p["data"]
                calls.append({"id": d.get("id"), "name": d.get("name"), "args": d.get("args", {})})
            elif p.get("kind") == "data" and ktype == "function_response":
                responses.append(p["data"])
            elif p.get("kind") == "text" and p.get("text"):
                texts.append(p["text"])
        if calls or texts:
            turn += 1
            events.append({"type": "llm", "turn": turn, "usage": usage, "text": "\n".join(texts) or None, "calls": calls})
            for c in calls:
                ev = {"type": "tool", "id": c["id"], "name": c["name"], "args": c["args"], "response": None}
                pending[c["id"] or f"{c['name']}#{len(pending)}"] = ev
                events.append(ev)
        for r in responses:
            key = r.get("id")
            ev = pending.pop(key, None) if key in pending else None
            if ev is None:  # fall back: first unanswered call with the same name
                for k, v in list(pending.items()):
                    if v["name"] == r.get("name") and v["response"] is None:
                        ev = pending.pop(k)
                        break
            if ev is not None:
                ev["response"] = r.get("response")
    return events


def _usage(u: dict[str, Any] | None) -> dict[str, int] | None:
    if not u:
        return None
    out = {"input": int(u.get("promptTokenCount", 0)), "output": int(u.get("candidatesTokenCount", 0)),
           "total": int(u.get("totalTokenCount", 0))}
    if u.get("thoughtsTokenCount"):
        out["reasoning"] = int(u["thoughtsTokenCount"])
    return out


def final_text(task: dict[str, Any]) -> str:
    texts = [p.get("text", "") for m in task.get("history", []) if m.get("role") == "agent"
             for p in m.get("parts", []) if p.get("kind") == "text" and p.get("text")]
    return texts[-1] if texts else ""


def summarize(events: list[dict[str, Any]]) -> dict[str, Any]:
    llm = [e for e in events if e["type"] == "llm"]
    tools = [e for e in events if e["type"] == "tool"]
    usage = {"input": 0, "output": 0, "total": 0}
    for e in llm:
        for k in usage:
            usage[k] += (e["usage"] or {}).get(k, 0)
    return {"llm_turns": len(llm), "tool_calls": len(tools),
            "tools": sorted({t["name"] for t in tools}), "usage": usage}


# ---------------------------------------------------------------------------
# A2A client
# ---------------------------------------------------------------------------
def send_task(url: str, text: str, timeout: float = 300.0) -> dict[str, Any]:
    import httpx

    payload = {
        "jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send",
        "params": {"message": {"role": "user", "kind": "message", "messageId": str(uuid.uuid4()),
                               "parts": [{"kind": "text", "text": text}]},
                   "configuration": {"blocking": True}},
    }
    r = httpx.post(url, json=payload, timeout=timeout)
    r.raise_for_status()
    body = r.json()
    if "error" in body:
        raise RuntimeError(f"A2A error: {body['error']}")
    return body["result"]


# ---------------------------------------------------------------------------
# Langfuse recording
# ---------------------------------------------------------------------------
def load_repo_env() -> None:
    """Populate LANGFUSE_* from the repo's .env when not already in the environment."""
    if not REPO_ENV.exists():
        return
    for line in REPO_ENV.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            if k.strip().startswith("LANGFUSE_") and v.strip() and not os.environ.get(k.strip()):
                os.environ[k.strip()] = v.strip()


def record(events: list[dict[str, Any]], model: str) -> None:
    """Create child observations for the current trace from the event list."""
    from langfuse import get_client

    lf = get_client()
    for e in events:
        if e["type"] == "llm":
            name = f"llm-turn #{e['turn']}" + (" (final)" if e["text"] and not e["calls"] else "")
            with _obs(lf, "generation", name, model=model) as g:
                g.update(input={"tool_calls_requested": [c["name"] for c in e["calls"]]} if e["calls"] else None,
                         output=e["text"] or {"function_calls": e["calls"]},
                         usage_details=e["usage"] or None)
        elif e["type"] == "tool":
            with _obs(lf, "tool", e["name"]) as t:
                t.update(input=e["args"], output=e["response"])


def _obs(lf, as_type: str, name: str, **kw):
    try:
        return lf.start_as_current_observation(as_type=as_type, name=name, **kw)
    except (ValueError, TypeError):  # older SDK without the "tool" type
        return lf.start_as_current_observation(as_type="span", name=name)


def run_traced(task_text: str, url: str | None, fixture: str | None, model: str) -> dict[str, Any]:
    from langfuse import get_client, observe, propagate_attributes

    @observe(name="coder-task", as_type="agent", capture_input=False, capture_output=False)
    def _run() -> dict[str, Any]:
        lf = get_client()
        t0 = time.time()
        task = json.loads(Path(fixture).read_text())["result"] if fixture else send_task(url, task_text)
        elapsed = round(time.time() - t0, 2)
        events = history_to_events(task)
        record(events, model)
        out = final_text(task)
        summary = summarize(events) | {"state": task.get("status", {}).get("state"), "seconds": elapsed,
                                       "trace_id": lf.get_current_trace_id()}
        # root observation = the trace: its input/output become the trace's input/output (SDK v4)
        lf.update_current_span(input=task_text, output=out, metadata=summary)
        return summary

    # SDK v4: trace-level tags/metadata/name are propagated to every observation created inside
    with propagate_attributes(trace_name="coder-task", tags=["coder", "a2a", "step-3"],
                              metadata={"agent": "kagent/coder", "model": model,
                                        "source": "fixture" if fixture else str(url)}):
        return _run()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default=DEFAULT_TASK)
    ap.add_argument("--url", default=os.environ.get("KAGENT_A2A_URL", DEFAULT_A2A_URL))
    ap.add_argument("--fixture", help="replay a saved A2A JSON instead of calling the agent")
    ap.add_argument("--model", default=os.environ.get("CODER_MODEL", "gemini-3.5-flash-lite"))
    args = ap.parse_args()

    load_repo_env()
    missing = [k for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL") if not os.environ.get(k)]
    if missing:
        print(f"missing env: {', '.join(missing)} (put keys in .env; LANGFUSE_BASE_URL=http://<vm-ip>:30300)", file=sys.stderr)
        return 2

    from langfuse import get_client

    summary = run_traced(args.task, args.url, args.fixture, args.model)
    lf = get_client()
    lf.flush()
    url = lf.get_trace_url(trace_id=summary["trace_id"]) or (
        f"{os.environ['LANGFUSE_BASE_URL'].rstrip('/')}/project/{os.environ.get('LANGFUSE_PROJECT_ID', 'asdlc')}/traces/{summary['trace_id']}")
    print(json.dumps(summary, indent=2))
    print(f"\ntrace: {url}")
    return 0 if summary.get("state") == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
