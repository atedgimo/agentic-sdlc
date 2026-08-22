"""HTTP API of the orchestrator (FastAPI).

    POST /tasks                    {goal | request, project?, pipeline?, agent?, max_loops?, auto_approve?} → 202
    POST /features                 FeatureRequest JSON → a feature-pipeline task (202)
    POST /features/markdown        raw markdown with front-matter (text/markdown) → same (202)
    GET  /tasks?state=             newest first (optional state filter)
    GET  /tasks/{id}               full record: cursor, attempts (step, gate, verdict, artifact…), artifacts, pending, decisions
    POST /tasks/{id}/decision      {decision: approve|changes|cancel|retry, comment?} — HITL
    GET  /agents                   declared graph + live agent cards
    GET  /healthz · GET /          small built-in UI (static/index.html); /docs = OpenAPI
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import __version__, tracing
from .a2a import A2AClient
from .markdown import parse_feature_markdown
from .models import FeatureRequest, Task, TaskSpec, TaskState
from .registry import load_pipeline
from .service import Orchestrator
from .store import JsonFileRepository, PostgresRepository

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


class DecisionBody(BaseModel):
    decision: Literal["approve", "changes", "cancel", "retry"]
    comment: str | None = None


def build_default_orchestrator() -> Orchestrator:
    tracing.setup()
    state_path = os.environ.get("STATE_PATH", "./tasks.json")
    repo = PostgresRepository(import_from=state_path) if os.environ.get("PGHOST") else JsonFileRepository(state_path)
    return Orchestrator(repo, load_pipeline(), model=os.environ.get("CODER_MODEL", "gemini-3.5-flash-lite"))


def create_app(orchestrator: Orchestrator | None = None) -> FastAPI:
    orch = orchestrator or build_default_orchestrator()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await orch.repo.init()
        log.info("repository: %s", orch.repo.kind)
        for task_id in await orch.recover():
            log.warning("resuming task %s after restart", task_id)
            schedule(orch.run_task(task_id))
        try:
            yield
        finally:
            await orch.repo.close()

    app = FastAPI(title="ASDLC Orchestrator", version=__version__, lifespan=lifespan)
    app.state.orchestrator = orch
    app.state.background: set[asyncio.Task[Any]] = set()

    def schedule(coro) -> None:
        t = asyncio.create_task(coro)
        app.state.background.add(t)
        t.add_done_callback(app.state.background.discard)

    async def _create_and_run(spec: TaskSpec) -> dict[str, str]:
        try:
            task = await orch.create(spec)
        except KeyError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        schedule(orch.run_task(task.id))
        return {"id": task.id, "state": task.state, "pipeline": task.cursor.pipeline}

    @app.post("/tasks", status_code=202)
    async def create_task(spec: TaskSpec) -> dict[str, str]:
        return await _create_and_run(spec)

    @app.post("/features", status_code=202)
    async def create_feature(request: FeatureRequest, auto_approve: bool = False, max_loops: int | None = None) -> dict[str, str]:
        return await _create_and_run(TaskSpec(request=request, auto_approve=auto_approve, max_loops=max_loops))

    @app.post("/features/markdown", status_code=202)
    async def create_feature_markdown(req: Request, source_ref: str | None = None, auto_approve: bool = False,
                                      max_loops: int | None = None) -> dict[str, str]:
        text = (await req.body()).decode("utf-8", errors="replace")
        try:
            fr = parse_feature_markdown(text, source_ref=source_ref, source="file")
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"invalid feature markdown: {exc}")
        return await _create_and_run(TaskSpec(request=fr, auto_approve=auto_approve, max_loops=max_loops))

    @app.get("/tasks")
    async def list_tasks(state: TaskState | None = Query(default=None)) -> list[Task]:
        tasks = await orch.repo.list()
        return [t for t in tasks if state is None or t.state is state]

    @app.get("/tasks/{task_id}")
    async def get_task(task_id: str) -> Task:
        task = await orch.repo.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")
        return task

    @app.post("/tasks/{task_id}/decision")
    async def decide(task_id: str, body: DecisionBody = Body(...)) -> Task:
        try:
            task = await orch.decide(task_id, body.decision, body.comment)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if task.state is TaskState.running:
            schedule(orch.run_task(task.id))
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
        return {"agents": out, "pipelines": {n: [s.model_dump() for s in steps] for n, steps in orch.pipeline.pipelines.items()},
                "pipeline": [s.model_dump() for s in orch.pipeline.steps]}

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def ui() -> str:
        return (STATIC / "index.html").read_text()

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        tasks = await orch.repo.list()
        return {
            "status": "ok",
            "version": __version__,
            "tasks": len(tasks),
            "awaiting_approval": sum(1 for t in tasks if t.state is TaskState.awaiting_approval),
            "repository": orch.repo.kind,
            "state_path": str(getattr(orch.repo, "path", getattr(orch.repo, "import_from", "")) or ""),
            "tracing": tracing.configured(),
        }

    return app
