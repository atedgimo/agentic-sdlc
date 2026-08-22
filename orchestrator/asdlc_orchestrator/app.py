"""HTTP API of the orchestrator (FastAPI).

    POST /tasks            {goal, project?, agent?}  → 202 {id, state}; the run is scheduled in-process
    GET  /tasks            newest first
    GET  /tasks/{id}       full record incl. attempts, summary, report, trace_url
    GET  /agents           declared graph + live agent cards
    GET  /healthz
    GET  /                 small built-in UI (static/index.html); /docs = OpenAPI
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from . import __version__, tracing
from .a2a import A2AClient
from .models import Task, TaskSpec
from .registry import load_pipeline
from .service import Orchestrator
from .store import JsonFileRepository

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


def build_default_orchestrator() -> Orchestrator:
    tracing.setup()
    repo = JsonFileRepository(os.environ.get("STATE_PATH", "./tasks.json"))
    pipeline = load_pipeline()
    return Orchestrator(repo, pipeline, model=os.environ.get("CODER_MODEL", "gemini-3.5-flash-lite"))


def create_app(orchestrator: Orchestrator | None = None) -> FastAPI:
    app = FastAPI(title="ASDLC Orchestrator", version=__version__)
    orch = orchestrator or build_default_orchestrator()
    app.state.orchestrator = orch
    app.state.background: set[asyncio.Task[Any]] = set()

    def schedule(coro) -> None:
        t = asyncio.create_task(coro)
        app.state.background.add(t)
        t.add_done_callback(app.state.background.discard)

    @app.post("/tasks", status_code=202)
    async def create_task(spec: TaskSpec) -> dict[str, str]:
        task = orch.create(spec)
        schedule(orch.run_task(task.id))
        return {"id": task.id, "state": task.state}

    @app.get("/tasks")
    async def list_tasks() -> list[Task]:
        return orch.repo.list()

    @app.get("/tasks/{task_id}")
    async def get_task(task_id: str) -> Task:
        task = orch.repo.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")
        return task

    @app.get("/agents")
    async def agents() -> dict[str, Any]:
        out: list[dict[str, Any]] = []
        for name, ref in orch.pipeline.agents.items():
            entry: dict[str, Any] = {"name": name, "a2a_url": ref.a2a_url}
            try:
                card = await A2AClient(ref.a2a_url).agent_card()
                entry["card"] = {k: card.get(k) for k in ("name", "description", "protocolVersion", "url")}
            except Exception as exc:
                entry["error"] = f"{type(exc).__name__}: {exc}"
            out.append(entry)
        return {"agents": out, "pipeline": [s.model_dump() for s in orch.pipeline.steps]}

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def ui() -> str:
        """Small built-in UI: submit a task, watch the list, read reports (static/index.html)."""
        return (STATIC / "index.html").read_text()

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        repo = orch.repo
        return {
            "status": "ok",
            "version": __version__,
            "tasks": len(repo.list()),
            "state_path": str(getattr(repo, "path", "memory")),
            "tracing": tracing.configured(),
        }

    return app
