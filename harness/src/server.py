"""One A2A endpoint per alternative Coder harness (step 15).

The orchestrator is not modified and knows nothing about harnesses: `registry.load_pipeline` honours `CODER_A2A_URL`,
so pointing that env var at

    http://harness.<namespace>.svc.cluster.local:8080/a2a/mini/     (arm C — mini-swe-agent, bash only)
    http://harness.<namespace>.svc.cluster.local:8080/a2a/goose/    (arm B — Goose over our MCP ToolServer)

swaps the Coder for that harness and nothing else. This server speaks the small slice of A2A the orchestrator's client
uses (`message/send`, `message/stream`, `tasks/get`) and answers with a kagent-shaped Task whose history
`a2a.history_to_events` reads exactly as it reads a real agent's.

The harness works in the task's own clone on the shared workspace PVC — the very directory the orchestrator prepared
and will accept, roll back or push afterwards — so all three arms are measured on the same workspace, the same gates
and the same evaluators.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import time
import uuid
from typing import Any, AsyncIterator, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

import events as ev

log = logging.getLogger("harness")
WORKSPACE = os.environ.get("WORKSPACE", "/workspace")
PROJECT_LINE = re.compile(r"^Project directory:\s*(\S+)", re.MULTILINE)
HEARTBEAT_SECONDS = 15.0  # the orchestrator's httpx read timeout is 300 s — never let a stream go quiet
_tasks: dict[str, dict[str, Any]] = {}


def project_dir_of(prompt: str) -> str:
    """The clone the orchestrator told the agent to work in ("Project directory: tasks/<task-id>")."""
    m = PROJECT_LINE.search(prompt or "")
    return m.group(1).strip().strip("`") if m else ""


def head_of(workdir: str) -> str:
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=workdir, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise RuntimeError(f"git cannot read {workdir}: {(out.stderr or '').strip()[:200]}")
    return out.stdout.strip()


def _text_of(params: dict[str, Any]) -> str:
    parts = ((params or {}).get("message") or {}).get("parts") or []
    return "\n".join(p.get("text", "") for p in parts if p.get("kind") == "text").strip()


def run_arm(arm: str, prompt: str) -> dict[str, Any]:
    """Run one attempt with `arm` and return the kagent-shaped A2A task (blocking; called in a worker thread)."""
    project = project_dir_of(prompt)
    workdir = os.path.join(WORKSPACE, project) if project else WORKSPACE
    if not os.path.isdir(os.path.join(workdir, ".git")):
        raise RuntimeError(f"no clone at {workdir!r} — the prompt's 'Project directory:' line is the workspace contract")
    base = head_of(workdir)
    started = time.time()

    if arm == "mini":
        from backends import mini

        out = mini.run(prompt, workdir)
        task = ev.synthesize(workdir, base, project, out["transcript"], out["final_text"], out["usage"])
    elif arm == "goose":
        from backends import goose

        out = goose.run(prompt, workdir, project)
        task = (ev.build_task(out["tool_calls"], out["final_text"], usage=out["usage"])
                if out.get("tool_calls") is not None
                else ev.synthesize(workdir, base, project, out["transcript"], out["final_text"], out["usage"]))
    else:
        raise ValueError(f"unknown harness arm {arm!r}")

    log.info("arm=%s project=%s steps=%s cost=%.4f seconds=%.1f", arm, project, out.get("steps"),
             out.get("cost") or 0.0, time.time() - started)
    task["metadata"] = {"harness": arm, "steps": out.get("steps"), "harness_cost_usd": out.get("cost"),
                        "exit_status": out.get("exit_status"), "seconds": round(time.time() - started, 1)}
    return task


def create_app(runner: Callable[[str, str], dict[str, Any]] = run_arm) -> FastAPI:
    app = FastAPI(title="ASDLC harness adapters", version="0.1.0")

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {"status": "ok", "workspace": WORKSPACE, "arms": ["mini", "goose"], "tasks": len(_tasks)}

    @app.get("/a2a/{arm}/.well-known/agent-card.json")
    async def card(arm: str) -> dict[str, Any]:
        return {"name": f"coder-{arm}", "description": f"ASDLC step-15 bake-off arm: {arm}",
                "protocolVersion": "0.2.5", "url": f"/a2a/{arm}/", "capabilities": {"streaming": True}}

    async def _run(arm: str, prompt: str, task_id: str) -> dict[str, Any]:
        task = await asyncio.to_thread(runner, arm, prompt)
        task["id"] = task_id
        _tasks[task_id] = task
        return task

    def _failed(task_id: str, exc: Exception) -> dict[str, Any]:
        task = ev.build_task([], f"{type(exc).__name__}: {exc}", task_id=task_id, state="failed")
        _tasks[task_id] = task
        return task

    @app.post("/a2a/{arm}/")
    async def rpc(arm: str, request: Request) -> Any:
        body = await request.json()
        method, params, rid = body.get("method"), body.get("params") or {}, body.get("id")

        if method == "tasks/get":
            task = _tasks.get(params.get("id"))
            if task is None:
                return JSONResponse({"jsonrpc": "2.0", "id": rid, "error": {"code": -32001, "message": "task not found"}})
            return {"jsonrpc": "2.0", "id": rid, "result": task}

        if method == "message/send":
            task_id = uuid.uuid4().hex
            try:
                task = await _run(arm, _text_of(params), task_id)
            except Exception as exc:
                log.exception("arm %s failed", arm)
                task = _failed(task_id, exc)
            return {"jsonrpc": "2.0", "id": rid, "result": task}

        if method == "message/stream":
            task_id = uuid.uuid4().hex
            prompt = _text_of(params)

            async def stream() -> AsyncIterator[str]:
                work = asyncio.create_task(_run(arm, prompt, task_id))
                while not work.done():  # keepalives: a silent stream would hit the client's read timeout
                    try:
                        await asyncio.wait_for(asyncio.shield(work), timeout=HEARTBEAT_SECONDS)
                    except asyncio.TimeoutError:
                        yield "data: " + json.dumps({"jsonrpc": "2.0", "id": rid, "result": {
                            "kind": "status-update", "taskId": task_id, "final": False,
                            "status": {"state": "working"}}}) + "\n\n"
                try:
                    task = work.result()
                except Exception as exc:
                    log.exception("arm %s failed", arm)
                    task = _failed(task_id, exc)
                yield "data: " + json.dumps({"jsonrpc": "2.0", "id": rid,
                                             "result": {**task, "kind": "task"}}) + "\n\n"

            return StreamingResponse(stream(), media_type="text/event-stream",
                                     headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

        return JSONResponse({"jsonrpc": "2.0", "id": rid,
                             "error": {"code": -32601, "message": f"method {method!r} not supported"}})

    return app


app = create_app()


def main() -> None:
    import uvicorn

    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8080")), log_level="info")


if __name__ == "__main__":
    main()
