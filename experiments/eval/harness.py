"""The orchestrator is the harness: every item becomes a task (one Langfuse trace) and the task record is the evidence.

Step 11: an item's `setup.files` travel in the task spec (`setup`) and land as a commit on the task's own fresh clone
of the target repository — no shared workspace, no kubectl, items of every family run concurrently. Evaluation tasks
never push or open pull requests (`git: local`) and run without project memory."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from .datasets import Item

TERMINAL = {"completed", "failed", "cancelled", "escalated"}


def setup_files(item: Item) -> dict[str, str]:
    return dict(((item.setup or {}).get("files") or {}))


def task_spec(item: Item, run: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(route, query, body) for the orchestrator."""
    ev = {"dataset": item.family, "item": item.id, "run": run}
    inp = item.input
    files = setup_files(item)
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
        return "/tasks", {}, {"goal": wi.get("title", item.id), "project": inp.get("project", "sample-project"), "setup": files,
                              "eval": {**ev, "step": "implement" if item.family == "coder" else "verify", "artifacts": artifacts, "work_item": 0}}
    if item.family == "e2e":
        body: dict[str, Any] = {"request": {**inp["request"], "source": "api"}, "auto_approve": True, "unattended": True,
                                "git": "local", "memory": False, "setup": files}
        if inp.get("max_loops") is not None:
            body["max_loops"] = int(inp["max_loops"])
        return "/tasks", {}, body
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


