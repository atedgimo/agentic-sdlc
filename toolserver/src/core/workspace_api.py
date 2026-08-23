"""The workspace lifecycle API — plain HTTP routes next to /mcp on the same FastMCP app (step 11).

The orchestrator drives one clone per task through it; the agents never see these routes (they only get MCP tools).

    GET    /workspace/health                 target repo reachable? token mounted?            → repo.reachable
    GET    /workspace/tasks                  the clones on the PVC (task id, dir, mtime)       → repo.list_clones
    POST   /workspace/tasks/{id}             {repo?, base?, depth?} clone + branch asdlc/<id>  → repo.clone
    GET    /workspace/tasks/{id}             head, branch, dirty, ahead, pushed                → repo.status
    DELETE /workspace/tasks/{id}             remove the clone (the remote branch stays)        → repo.remove
    POST   /workspace/tasks/{id}/apply       {files: {path: content}, message?}               → repo.apply
    POST   /workspace/tasks/{id}/accept      {message, push: true}  commit (+ push)            → repo.accept
    POST   /workspace/tasks/{id}/reset       {to?: commit}          back to the accepted state → repo.reset
    POST   /workspace/tasks/{id}/pr          {title, body, base?, draft?}  get-or-create the PR → repo.pull_request

Errors are JSON {"error": …}: 400 bad input, 404 no such clone, 409 git/GitHub refused, 500 anything else.
Git runs in a thread (the MCP server keeps serving tools) and one clone is never operated on concurrently.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any, Awaitable, Callable

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import repo
from .workspace import WorkspaceError

log = logging.getLogger(__name__)
_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def _body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _error(exc: Exception) -> JSONResponse:
    if isinstance(exc, WorkspaceError):
        return JSONResponse({"error": str(exc)}, status_code=404 if "no workspace clone" in str(exc) else 400)
    if isinstance(exc, repo.GitError):
        return JSONResponse({"error": str(exc)}, status_code=409)
    log.exception("workspace API failure")
    return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)


async def _locked(task_id: str, fn: Callable[..., Any], *args: Any) -> JSONResponse:
    async with _locks[task_id]:
        try:
            out = await run_in_threadpool(fn, *args)
        except Exception as exc:  # noqa: BLE001 — every failure becomes a JSON error
            return _error(exc)
    return JSONResponse(out)


def register(mcp: Any) -> None:
    """Attach the routes to a FastMCP instance (called once per server)."""

    @mcp.custom_route("/workspace/health", methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        try:
            out = await run_in_threadpool(repo.reachable, request.query_params.get("repo"), request.query_params.get("base"))
        except Exception as exc:  # noqa: BLE001
            out = {"repo": request.query_params.get("repo") or repo.target_repo(), "reachable": False, "token": repo.token() is not None,
                   "detail": str(exc)[:300]}
        out["clones"] = len(repo.list_clones())
        return JSONResponse(out)

    @mcp.custom_route("/workspace/tasks", methods=["GET"])
    async def clones(request: Request) -> JSONResponse:
        return JSONResponse({"tasks": await run_in_threadpool(repo.list_clones)})

    @mcp.custom_route("/workspace/tasks/{task_id}", methods=["GET", "POST", "DELETE"])
    async def task(request: Request) -> JSONResponse:
        task_id = request.path_params["task_id"]
        if request.method == "POST":
            body = await _body(request)
            log.info("workspace: clone for task %s (repo %s, base %s)", task_id, body.get("repo") or repo.target_repo(), body.get("base") or repo.target_base())
            return await _locked(task_id, repo.clone, task_id, body.get("repo"), body.get("base"), int(body.get("depth") or 50))
        if request.method == "DELETE":
            log.info("workspace: remove clone of task %s", task_id)
            return await _locked(task_id, lambda tid: {"task_id": tid, "removed": repo.remove(tid)}, task_id)
        return await _locked(task_id, repo.status, task_id)

    def action(name: str, fn: Callable[[str, dict[str, Any]], dict[str, Any]]) -> Callable[[Request], Awaitable[JSONResponse]]:
        async def handler(request: Request) -> JSONResponse:
            task_id = request.path_params["task_id"]
            body = await _body(request)
            log.info("workspace: %s on task %s", name, task_id)
            return await _locked(task_id, fn, task_id, body)

        handler.__name__ = f"workspace_{name}"
        return mcp.custom_route(f"/workspace/tasks/{{task_id}}/{name}", methods=["POST"])(handler)

    action("apply", lambda tid, b: repo.apply(tid, dict(b.get("files") or {}), b.get("message")))
    action("accept", lambda tid, b: repo.accept(tid, str(b.get("message") or "asdlc: accepted"), bool(b.get("push", True))))
    action("reset", lambda tid, b: repo.reset(tid, b.get("to")))

    def pr(task_id: str, body: dict[str, Any]) -> dict[str, Any]:
        st = repo.status(task_id)
        if not st.get("repo"):
            raise repo.GitError("the clone does not record its repository (re-create the workspace)")
        out = repo.pull_request(st["repo"], st["branch"], str(body.get("title") or st["branch"]), str(body.get("body") or ""),
                                body.get("base") or st.get("base"), bool(body.get("draft", True)))
        return {"task_id": task_id, "branch": st["branch"], **out}

    action("pr", pr)
