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
from pathlib import Path
from typing import Any

DEFAULT_TASK = (
    "In sample-project, make all tests in tests/test_calc.py pass by editing calc.py only "
    "(do not touch the tests). Run the tests after each change. When they pass, commit with a "
    "clear message and report what you changed."
)
DEFAULT_A2A_URL = "http://192.168.252.3:30083/api/a2a/kagent/coder/"
REPO_ENV = Path(__file__).resolve().parent.parent / ".env"


# The A2A client and the history→events mapping live in the orchestrator package (step 4).
from asdlc_orchestrator.a2a import final_text, history_to_events, send_task_sync, summarize  # noqa: E402
from asdlc_orchestrator.tracing import record_events  # noqa: E402


def send_task(url: str, text: str, timeout: float = 300.0) -> dict[str, Any]:
    return send_task_sync(url, text, timeout)


def load_repo_env() -> None:
    """Populate LANGFUSE_* from the repo's .env when not already in the environment."""
    if not REPO_ENV.exists():
        return
    for line in REPO_ENV.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            if k.strip().startswith("LANGFUSE_") and v.strip() and not os.environ.get(k.strip()):
                os.environ[k.strip()] = v.strip()


def run_traced(task_text: str, url: str | None, fixture: str | None, model: str) -> dict[str, Any]:
    from langfuse import get_client, observe, propagate_attributes

    @observe(name="coder-task", as_type="agent", capture_input=False, capture_output=False)
    def _run() -> dict[str, Any]:
        lf = get_client()
        t0 = time.time()
        task = json.loads(Path(fixture).read_text())["result"] if fixture else send_task(url, task_text)
        elapsed = round(time.time() - t0, 2)
        events = history_to_events(task)
        record_events(events, model)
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
