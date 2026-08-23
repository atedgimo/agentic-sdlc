"""The orchestrator is the harness: every item becomes a task (one Langfuse trace) and the task record is the evidence."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from typing import Any

import httpx

from .datasets import Item

TERMINAL = {"completed", "failed", "cancelled", "escalated"}


def task_spec(item: Item, run: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(route, query, body) for the orchestrator."""
    ev = {"dataset": item.family, "item": item.id, "run": run}
    inp = item.input
    if item.family == "pdm":
        return "/tasks", {}, {"request": {**inp, "source": "api"}, "eval": {**ev, "step": "spec"}}
    if item.family == "architect":
        return "/tasks", {}, {"goal": f"design for {inp['spec'].get('title', 'the spec')}", "eval": {**ev, "step": "design", "artifacts": {"spec": inp["spec"]}}}
    if item.family == "techlead":
        return "/tasks", {}, {"goal": f"plan for {inp['spec'].get('title', 'the ADR')}", "eval": {**ev, "step": "plan", "artifacts": {"spec": inp["spec"], "adr": inp["adr"]}}}
    if item.family in ("coder", "testing"):
        wi = dict(inp["work_item"])
        wi.setdefault("id", "E1")
        wi.setdefault("files_allowed", list(inp.get("files_allowed") or []))
        wi.setdefault("acceptance_criteria", [])
        wi.setdefault("depends_on", [])
        artifacts: dict[str, Any] = {"plan": {"tasks": [wi]}}
        if inp.get("spec"):
            artifacts["spec"] = inp["spec"]
        if inp.get("adr"):
            artifacts["adr"] = inp["adr"]
        return "/tasks", {}, {"goal": wi.get("title", item.id), "project": inp.get("project", "sample-project"),
                              "eval": {**ev, "step": "implement" if item.family == "coder" else "verify", "artifacts": artifacts, "work_item": 0}}
    if item.family == "e2e":
        q: dict[str, Any] = {"auto_approve": "true", "unattended": "true"}
        if inp.get("max_loops") is not None:
            q["max_loops"] = str(inp["max_loops"])
        return "/features", q, {**inp["request"], "source": "api"}
    raise ValueError(f"unknown family {item.family}")


class Orchestrator:
    def __init__(self, base_url: str, timeout: float = 30.0, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.http = httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=transport)

    async def close(self) -> None:
        await self.http.aclose()

    async def healthy(self) -> dict[str, Any]:
        r = await self.http.get("/healthz")
        r.raise_for_status()
        return r.json()

    async def start(self, item: Item, run: str) -> str:
        route, query, body = task_spec(item, run)
        r = await self.http.post(route, params=query, json=body)
        if r.status_code >= 400:
            raise RuntimeError(f"{route} → {r.status_code}: {r.text[:300]}")
        return str(r.json()["id"])

    async def wait(self, task_id: str, timeout: float = 600.0, poll: float = 2.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            r = await self.http.get(f"/tasks/{task_id}")
            r.raise_for_status()
            task = r.json()
            if task["state"] in TERMINAL:
                return task
            if task["state"] == "awaiting_approval":
                raise RuntimeError(f"task {task_id} paused ({task.get('pending', {}).get('kind')}) — evaluation runs must be unattended")
            if time.monotonic() > deadline:
                raise TimeoutError(f"task {task_id} still {task['state']} after {timeout:.0f}s")
            await asyncio.sleep(poll)

    async def strip_costs(self) -> dict[str, dict[str, float]]:
        try:
            r = await self.http.get("/cost/strips", params={"range": "30d"})
            r.raise_for_status()
            return dict(r.json().get("strips") or {})
        except Exception:
            return {}


class Workspace:
    """Applies an item's project state through the ToolServer pod (kubectl exec — the same path as `make workspace-reset`)."""

    def __init__(self, enabled: bool, context: str | None = None, namespace: str | None = None) -> None:
        self.enabled = enabled
        self.context = context or os.environ.get("KUBE_CONTEXT", "asdlc")
        self.namespace = namespace or os.environ.get("NS", "kagent")

    def apply(self, setup: dict[str, Any] | None) -> str:
        if not self.enabled or not setup:
            return "skipped"
        files = setup.get("files") or {}
        cmd = ["kubectl", "--context", self.context, "-n", self.namespace, "exec", "-i", "deploy/toolserver", "--",
               "python", "src/seed.py", "--force", "--apply", "-"]
        out = subprocess.run(cmd, input=json.dumps(files), capture_output=True, text=True, timeout=120)
        if out.returncode != 0:
            raise RuntimeError(f"workspace seed failed: {out.stderr.strip()[:300]}")
        return out.stdout.strip().splitlines()[-1] if out.stdout.strip() else "ok"
