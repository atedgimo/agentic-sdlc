"""HTTP API of the orchestrator (FastAPI).

    POST /tasks                    {goal | request, project?, pipeline?, agent?, max_loops?, auto_approve?} → 202
    POST /features                 FeatureRequest JSON → a feature-pipeline task (202)
    POST /features/markdown        raw markdown with front-matter (text/markdown) → same (202)
    GET  /tasks?state=             newest first (optional state filter)
    GET  /tasks/{id}               full record: cursor, attempts (step, gate, verdict, artifact…), artifacts, pending, decisions
    POST /tasks/{id}/decision      {decision: approve|changes|cancel|retry, comment?, from_step?} — HITL
    GET  /stats · GET /cost/strips · GET /cost/summary?range= · GET /audit · GET /audit/export   (step 9: the v2 screens)
    GET  /events                   SSE: `snapshot` (all tasks) then `task` / `status` events; honours Last-Event-ID (replay),
                                   keepalive comment every SSE_KEEPALIVE_SECONDS (15); SSE_DROP_EVERY=N closes the stream after N events (demo)
    GET  /cost?since=<iso>         {"usd", "since", "source": langfuse|demo|unavailable} — Langfuse's own cost metric, cached 30 s
    GET  /config                   langfuse public URL/project, declared pipelines (for the UI)
    GET  /agents                   declared graph + live agent cards
    GET  /memory?project= · POST /memory · DELETE /memory/{id}      step 11: the project notes the prompts carry
    GET  /workspace · POST /workspace/gc?hours=                      step 11: target repo health; remove finished clones
    GET  /healthz · GET /          small built-in UI (static/index.html); /docs = OpenAPI
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import __version__, cost as costmod, k8s, stats as statsmod, tracing
from .a2a import A2AClient
from .cost import cost_since
from .events import sse
from .markdown import parse_feature_markdown
from .memory import KINDS, ProjectNote
from .models import FeatureRequest, Task, TaskSpec, TaskState
from .registry import load_pipeline
from .service import Orchestrator
from .store import JsonFileRepository, PostgresRepository
from .workspace import WorkspaceError, workspace_from_env

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


class DecisionBody(BaseModel):
    decision: Literal["approve", "changes", "cancel", "retry"]
    comment: str | None = None
    from_step: str | None = None  # retry only: re-run from an earlier step (hierarchical escalation)


class NoteBody(BaseModel):
    project: str = "sample-project"
    note: str
    kind: str = "manual"


def build_default_orchestrator() -> Orchestrator:
    tracing.setup()
    state_path = os.environ.get("STATE_PATH", "./tasks.json")
    repo = PostgresRepository(import_from=state_path) if os.environ.get("PGHOST") else JsonFileRepository(state_path)
    return Orchestrator(repo, load_pipeline(), model=os.environ.get("CODER_MODEL", "gemini-3.5-flash-lite"), workspace=workspace_from_env())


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

        def _done(done: asyncio.Task[Any]) -> None:
            app.state.background.discard(done)
            if not done.cancelled() and done.exception() is not None:  # a swallowed crash would strand the task silently
                log.error("background task failed", exc_info=done.exception())

        t.add_done_callback(_done)

    async def _create_and_run(spec: TaskSpec) -> dict[str, str]:
        try:
            task = await orch.create(spec)
        except KeyError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except WorkspaceError as exc:  # the clone could not be made — nothing runs on an unknown tree
            raise HTTPException(status_code=502, detail=f"workspace: {exc}")
        schedule(orch.run_task(task.id))
        return {"id": task.id, "state": task.state, "pipeline": task.cursor.pipeline}

    @app.post("/tasks", status_code=202)
    async def create_task(spec: TaskSpec) -> dict[str, str]:
        return await _create_and_run(spec)

    @app.post("/features", status_code=202)
    async def create_feature(request: FeatureRequest, auto_approve: bool = False, max_loops: int | None = None,
                             unattended: bool = False) -> dict[str, str]:
        return await _create_and_run(TaskSpec(request=request, auto_approve=auto_approve, max_loops=max_loops, unattended=unattended))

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
    async def list_tasks(state: TaskState | None = Query(default=None), run: str | None = None) -> list[Task]:
        tasks = await orch.repo.list()
        return [t for t in tasks if (state is None or t.state is state) and (run is None or (t.spec.eval is not None and t.spec.eval.run == run))]

    @app.get("/tasks/{task_id}")
    async def get_task(task_id: str) -> Task:
        task = await orch.repo.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")
        return task

    @app.post("/tasks/{task_id}/decision")
    async def decide(task_id: str, body: DecisionBody = Body(...)) -> Task:
        try:
            task = await orch.decide(task_id, body.decision, body.comment, body.from_step)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if task.state is TaskState.running:
            schedule(orch.run_task(task.id))
        return task

    @app.get("/agents")
    async def agents() -> dict[str, Any]:
        async def probe(name: str, url: str) -> dict[str, Any]:
            entry: dict[str, Any] = {"name": name, "a2a_url": url}
            if os.environ.get("DEMO_CLUSTER"):
                entry["card"] = {"name": name, "description": f"{name} (demo)"}
                return entry
            try:
                card = await asyncio.wait_for(A2AClient(url, timeout=3.0).agent_card(), 3.5)
                entry["card"] = {k: card.get(k) for k in ("name", "description", "protocolVersion", "url")}
            except Exception as exc:
                entry["error"] = f"{type(exc).__name__}: {exc}"
            return entry

        out = list(await asyncio.gather(*(probe(n, r.a2a_url) for n, r in orch.pipeline.agents.items())))
        if os.environ.get("DEMO_CLUSTER"):
            cluster = k8s.demo_cluster_view(list(orch.pipeline.agents))
        else:
            cluster = await k8s.cluster_view()
        midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        tool_calls = await costmod.tool_calls_since(midnight)
        if os.environ.get("DEMO_CLUSTER") and not tool_calls:
            tool_calls = [{"tool": "read_file", "count": 139}, {"tool": "run_pytest", "count": 86}, {"tool": "list_files", "count": 83},
                          {"tool": "write_file", "count": 61}, {"tool": "git_commit", "count": 58}]
        return {"agents": out, "pipelines": {n: [s.model_dump() for s in steps] for n, steps in orch.pipeline.pipelines.items()},
                "pipeline": [s.model_dump() for s in orch.pipeline.steps], "cluster": cluster, "tool_calls_today": tool_calls,
                "harness": k8s.HARNESS}

    @app.get("/stats")
    async def stats() -> dict[str, Any]:
        return statsmod.compute(await orch.repo.list())

    # ---- step 11: project memory + workspace -------------------------------------------------------
    @app.get("/memory")
    async def memory(project: str | None = None, active: bool = True, limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
        notes = await orch.repo.list_notes(project, active=active, limit=limit)
        return {"project": project, "notes": [n.model_dump(mode="json") for n in notes], "kinds": list(KINDS)}

    @app.post("/memory", status_code=201)
    async def add_note(body: NoteBody) -> dict[str, Any]:
        if body.kind not in KINDS:
            raise HTTPException(status_code=422, detail=f"kind must be one of {', '.join(KINDS)}")
        note = await orch.repo.add_note(ProjectNote(project=body.project, kind=body.kind, note=body.note.strip()[:300]))  # type: ignore[arg-type]
        await orch._event("memory", None, "you", f"noted [{note.kind}] {note.note[:220]}", {"kind": note.kind, "note_id": note.id, "project": note.project})
        return note.model_dump(mode="json")

    @app.delete("/memory/{note_id}")
    async def forget(note_id: int) -> dict[str, Any]:
        if not await orch.repo.deactivate_note(note_id):
            raise HTTPException(status_code=404, detail=f"note {note_id} not found (or already retired)")
        await orch._event("memory", None, "you", f"retired note #{note_id}", {"note_id": note_id, "retired": True})
        return {"id": note_id, "active": False}

    @app.get("/workspace")
    async def workspace() -> dict[str, Any]:
        return await orch.workspace.health()

    @app.post("/workspace/gc")
    async def workspace_gc(hours: float = Query(default=24.0, ge=0)) -> dict[str, Any]:
        return await orch.gc_workspaces(hours)

    @app.get("/cost/strips")
    async def cost_strips(range: str = "30d") -> dict[str, Any]:
        strips, source = await costmod.strips(await orch.repo.list(), range)
        return {"range": range, "source": source, "strips": strips}

    @app.get("/cost/summary")
    async def cost_summary(range: Literal["today", "7d", "30d"] = "7d", since: str | None = None) -> dict[str, Any]:
        since_dt = None
        if since:
            try:
                since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=422, detail="since must be an ISO-8601 timestamp")
            if since_dt.tzinfo is None:
                since_dt = since_dt.replace(tzinfo=timezone.utc)
        return await costmod.summary(await orch.repo.list(), range, since=since_dt)

    def _parse_ts(value: str | None, name: str) -> datetime | None:
        if not value:
            return None
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=422, detail=f"{name} must be an ISO-8601 timestamp")
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    @app.get("/audit")
    async def audit(since: str | None = None, until: str | None = None, kinds: str | None = None, q: str | None = None,
                    before: int | None = None, limit: int = Query(default=50, ge=1, le=500), task_id: str | None = None) -> dict[str, Any]:
        kind_list = [k.strip() for k in kinds.split(",") if k.strip()] if kinds else None
        rows = await orch.repo.list_events(since=_parse_ts(since, "since"), until=_parse_ts(until, "until"), kinds=kind_list, q=q,
                                           before=before, limit=limit + 1, task_id=task_id)
        more = len(rows) > limit
        rows = rows[:limit]
        return {"events": [e.model_dump(mode="json") for e in rows], "next_before": rows[-1].id if more and rows else None}

    @app.get("/audit/export")
    async def audit_export(since: str | None = None, until: str | None = None, kinds: str | None = None, q: str | None = None) -> JSONResponse:
        kind_list = [k.strip() for k in kinds.split(",") if k.strip()] if kinds else None
        rows = await orch.repo.list_events(since=_parse_ts(since, "since"), until=_parse_ts(until, "until"), kinds=kind_list, q=q, limit=5000)
        return JSONResponse([e.model_dump(mode="json") for e in rows],
                            headers={"Content-Disposition": f'attachment; filename="asdlc-audit-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.json"'})

    @app.get("/events")
    async def events(request: Request) -> StreamingResponse:
        """Server-Sent Events. The first frame is a `snapshot` of every task (its id = the hub's latest event id, so a
        reconnecting browser resumes from there); then one frame per hub event. Replays from Last-Event-ID."""
        last_id = request.headers.get("last-event-id") or request.query_params.get("lastEventId") or ""
        drop_every = int(os.environ.get("SSE_DROP_EVERY", "0") or 0)
        keepalive = float(os.environ.get("SSE_KEEPALIVE_SECONDS", "15") or 15)

        async def gen():
            q = orch.hub.subscribe()
            sent = 0
            # after a restart the hub's ids start again at 1 — a stale Last-Event-ID must not suppress the new stream
            last_sent = min(int(last_id), orch.hub.latest_id) if last_id.isdigit() else orch.hub.latest_id
            try:
                yield "retry: 1000\n\n"  # browsers wait this long before reconnecting (default ≈3 s)
                tasks = await orch.repo.list()
                recent = [e for e in orch.hub.replay(0) if e.get("type") == "status"][-50:]
                yield sse("snapshot", json.dumps({"tasks": [t.model_dump(mode="json") for t in tasks], "recent": recent}), orch.hub.latest_id)
                if last_id.isdigit():
                    for ev in orch.hub.replay(int(last_id)):
                        if drop_every and sent >= drop_every:
                            break
                        yield sse(ev["type"], json.dumps(ev), ev["id"])
                        last_sent, sent = ev["id"], sent + 1
                while not (drop_every and sent >= drop_every):
                    if await request.is_disconnected():
                        return
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=keepalive)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    if ev["id"] <= last_sent:  # already replayed
                        continue
                    yield sse(ev["type"], json.dumps(ev), ev["id"])
                    last_sent, sent = ev["id"], sent + 1
                log.info("SSE_DROP_EVERY=%d reached — closing the stream on purpose", drop_every)
            finally:
                orch.hub.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/cost")
    async def cost(since: str | None = None) -> dict[str, Any]:
        try:
            since_dt = (datetime.fromisoformat(since.replace("Z", "+00:00")) if since
                        else datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0))
        except ValueError:
            raise HTTPException(status_code=422, detail="since must be an ISO-8601 timestamp")
        if since_dt.tzinfo is None:
            since_dt = since_dt.replace(tzinfo=timezone.utc)
        usd, source = await cost_since(since_dt)
        return {"usd": usd, "since": since_dt.isoformat(), "source": source}

    @app.get("/config")
    async def config() -> dict[str, Any]:
        return {
            "langfuse_public_url": (os.environ.get("LANGFUSE_PUBLIC_URL") or os.environ.get("LANGFUSE_BASE_URL") or "").rstrip("/"),
            "langfuse_project": os.environ.get("LANGFUSE_PROJECT_ID") or os.environ.get("LANGFUSE_PROJECT", "asdlc"),
            "version": __version__,
            "agents": list(orch.pipeline.agents),
            "git": {"enabled": orch.workspace.enabled, "repo": orch.target_repo or getattr(orch.workspace, "repo", None),
                    "base": orch.target_base or getattr(orch.workspace, "base", None) or "main"},
            "pipelines": {n: [{"step": s.step, "agent": s.agent, "gate": s.gate, "on_fail": s.on_fail, "max_loops": s.max_loops,
                               "approval": s.approval, "per_work_item": s.per_work_item, "artifact_kind": s.artifact_kind,
                               "tool_policy": s.tool_policy}
                              for s in steps] for n, steps in orch.pipeline.pipelines.items()},
        }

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
            "workspace": orch.workspace.enabled,
        }

    return app
