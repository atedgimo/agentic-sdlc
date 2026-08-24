"""The git-backed workspace seen from the orchestrator (step 11).

Every task gets its own clone of the target repository on the ToolServer's PVC (`tasks/<task-id>`, branch
`asdlc/<task-id>`), driven through the ToolServer's /workspace HTTP API:

    create   on task creation            clone + branch (+ apply the task's setup files)
    accept   after a PASSED gate         commit what the agents left, push when the task's git mode is "remote"
    reset    after a FAILED gate         back to the last accepted commit — a rejected attempt leaves no trace
    pr       on completion               get-or-create the branch's draft pull request
    remove   `make workspace-gc`         drop the clone of a finished task (the remote branch stays)

`WorkspaceClient` talks HTTP; `NullWorkspace` (no WORKSPACE_API_URL) keeps the pre-step-11 behaviour — agents work in
the shared `<project>` directory and nothing is pushed; `FakeWorkspace` is the in-memory stand-in for tests and the demo.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

log = logging.getLogger(__name__)
DEFAULT_REPO = "example/asdlc-sample-calc"


class WorkspaceError(RuntimeError):
    """The workspace API refused or could not be reached — the engine never continues on an unknown tree."""


class NullWorkspace:
    enabled = False
    repo: str | None = None

    async def create(self, task_id: str, repo: str | None = None, base: str | None = None) -> dict[str, Any]:
        raise WorkspaceError("workspace API not configured")

    async def apply(self, task_id: str, files: dict[str, str]) -> dict[str, Any]:
        raise WorkspaceError("workspace API not configured")

    async def accept(self, task_id: str, message: str, push: bool = True) -> dict[str, Any]:
        raise WorkspaceError("workspace API not configured")

    async def reset(self, task_id: str, to: str | None = None) -> dict[str, Any]:
        raise WorkspaceError("workspace API not configured")

    async def status(self, task_id: str) -> dict[str, Any]:
        raise WorkspaceError("workspace API not configured")

    async def list(self) -> list[dict[str, Any]]:
        raise WorkspaceError("workspace API not configured")

    async def pull_request(self, task_id: str, title: str, body: str, base: str | None = None, draft: bool = True) -> dict[str, Any]:
        raise WorkspaceError("workspace API not configured")

    async def remove(self, task_id: str) -> dict[str, Any]:
        raise WorkspaceError("workspace API not configured")

    async def health(self) -> dict[str, Any]:
        return {"enabled": False}


class WorkspaceClient(NullWorkspace):
    """HTTP client of the ToolServer's /workspace routes (see toolserver/src/core/workspace_api.py)."""

    enabled = True

    def __init__(self, base_url: str, timeout: float = 240.0, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._transport = transport

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=self._timeout, transport=self._transport) as c:
                r = await c.request(method, path, json=body)
        except httpx.HTTPError as exc:
            raise WorkspaceError(f"workspace API unreachable ({method} {path}): {type(exc).__name__}: {exc}") from exc
        try:
            data = r.json()
        except ValueError:
            data = {"error": r.text[:300]}
        if r.status_code >= 400:
            raise WorkspaceError(f"workspace API refused {method} {path} ({r.status_code}): {data.get('error') or data}")
        return data if isinstance(data, dict) else {"data": data}

    async def create(self, task_id: str, repo: str | None = None, base: str | None = None) -> dict[str, Any]:
        return await self._call("POST", f"/workspace/tasks/{task_id}", {k: v for k, v in {"repo": repo, "base": base}.items() if v})

    async def apply(self, task_id: str, files: dict[str, str]) -> dict[str, Any]:
        return await self._call("POST", f"/workspace/tasks/{task_id}/apply", {"files": files})

    async def accept(self, task_id: str, message: str, push: bool = True) -> dict[str, Any]:
        return await self._call("POST", f"/workspace/tasks/{task_id}/accept", {"message": message, "push": push})

    async def reset(self, task_id: str, to: str | None = None) -> dict[str, Any]:
        return await self._call("POST", f"/workspace/tasks/{task_id}/reset", {"to": to} if to else {})

    async def status(self, task_id: str) -> dict[str, Any]:
        return await self._call("GET", f"/workspace/tasks/{task_id}")

    async def list(self) -> list[dict[str, Any]]:
        return list((await self._call("GET", "/workspace/tasks")).get("tasks") or [])

    async def pull_request(self, task_id: str, title: str, body: str, base: str | None = None, draft: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {"title": title, "body": body, "draft": draft}
        if base:
            payload["base"] = base
        return await self._call("POST", f"/workspace/tasks/{task_id}/pr", payload)

    async def remove(self, task_id: str) -> dict[str, Any]:
        return await self._call("DELETE", f"/workspace/tasks/{task_id}")

    async def health(self) -> dict[str, Any]:
        try:
            return {"enabled": True, **(await self._call("GET", "/workspace/health"))}
        except WorkspaceError as exc:
            return {"enabled": True, "reachable": False, "detail": str(exc)[:300]}


class FakeWorkspace(NullWorkspace):
    """In-memory workspace for tests and the demo: records every call, hands out deterministic heads and PR urls.
    `fail` = operations that raise WorkspaceError (e.g. {"accept"}); `pushed` = branch → head as the 'remote' sees it."""

    enabled = True

    def __init__(self, repo: str = DEFAULT_REPO, base: str = "main", fail: set[str] | None = None) -> None:
        self.repo, self.base, self.fail = repo, base, set(fail or ())
        self.calls: list[tuple[str, str, dict[str, Any]]] = []  # (op, task_id, args)
        self.heads: dict[str, str] = {}
        self.files: dict[str, dict[str, str]] = {}
        self.pushed: dict[str, str] = {}
        self.prs: dict[str, dict[str, Any]] = {}
        self.removed: set[str] = set()
        self.modified: dict[str, float] = {}
        self._n = 0

    def _next(self) -> str:
        self._n += 1
        return f"{self._n:07x}" + "0" * 33

    def _record(self, op: str, task_id: str, **args: Any) -> None:
        self.calls.append((op, task_id, args))
        if op in self.fail:
            raise WorkspaceError(f"workspace API refused {op} for {task_id} (fake failure)")

    def _branch(self, task_id: str) -> str:
        return f"asdlc/{task_id}"

    def _url(self, task_id: str) -> str:
        return f"https://github.com/{self.repo}/tree/{self._branch(task_id)}"

    async def create(self, task_id: str, repo: str | None = None, base: str | None = None) -> dict[str, Any]:
        self._record("create", task_id, repo=repo, base=base)
        import time as _time

        self.heads[task_id] = self._next()
        self.files[task_id] = {}
        self.modified[task_id] = _time.time()
        return {"task_id": task_id, "dir": f"tasks/{task_id}", "branch": self._branch(task_id), "base": base or self.base,
                "repo": repo or self.repo, "head": self.heads[task_id], "branch_url": self._url(task_id)}

    async def apply(self, task_id: str, files: dict[str, str]) -> dict[str, Any]:
        self._record("apply", task_id, files=dict(files))
        self.files[task_id].update(files)
        if files:
            self.heads[task_id] = self._next()
        return {"task_id": task_id, "written": list(files), "committed": bool(files), "head": self.heads[task_id]}

    async def accept(self, task_id: str, message: str, push: bool = True) -> dict[str, Any]:
        self._record("accept", task_id, message=message, push=push)
        self.heads[task_id] = self._next()
        if push:
            self.pushed[self._branch(task_id)] = self.heads[task_id]
        return {"task_id": task_id, "head": self.heads[task_id], "committed": True, "pushed": push, "branch": self._branch(task_id),
                "branch_url": self._url(task_id) if push else None}

    async def reset(self, task_id: str, to: str | None = None) -> dict[str, Any]:
        self._record("reset", task_id, to=to)
        before = self.heads.get(task_id)
        if to:
            self.heads[task_id] = to
        return {"task_id": task_id, "head": self.heads.get(task_id), "before": before}

    async def status(self, task_id: str) -> dict[str, Any]:
        self._record("status", task_id)
        return {"task_id": task_id, "dir": f"tasks/{task_id}", "repo": self.repo, "branch": self._branch(task_id), "head": self.heads.get(task_id),
                "dirty": False, "ahead": 0, "pushed": self._branch(task_id) in self.pushed, "branch_url": self._url(task_id)}

    async def list(self) -> list[dict[str, Any]]:
        import time as _time

        self.calls.append(("list", "", {}))
        return [{"task_id": tid, "dir": f"tasks/{tid}", "modified": self.modified.get(tid, _time.time())}
                for tid in self.heads if tid not in self.removed]

    async def pull_request(self, task_id: str, title: str, body: str, base: str | None = None, draft: bool = True) -> dict[str, Any]:
        self._record("pr", task_id, title=title, body=body, base=base, draft=draft)
        pr = self.prs.get(task_id)
        if pr is None:
            pr = self.prs[task_id] = {"number": len(self.prs) + 1, "url": f"https://github.com/{self.repo}/pull/{len(self.prs) + 1}", "created": True}
        else:
            pr = {**pr, "created": False}
        pr["title"], pr["body"] = title, body
        return {"task_id": task_id, "branch": self._branch(task_id), "url": pr["url"], "number": pr["number"], "created": pr["created"], "state": "open"}

    async def remove(self, task_id: str) -> dict[str, Any]:
        self._record("remove", task_id)
        existed = task_id in self.heads and task_id not in self.removed
        self.removed.add(task_id)
        return {"task_id": task_id, "removed": existed}

    async def health(self) -> dict[str, Any]:
        return {"enabled": True, "repo": self.repo, "base": self.base, "reachable": True, "token": True, "clones": len(self.heads) - len(self.removed)}


def workspace_from_env() -> NullWorkspace:
    url = os.environ.get("WORKSPACE_API_URL", "").strip()
    if not url:
        log.info("workspace API not configured (WORKSPACE_API_URL) — agents share the workspace directory, nothing is pushed")
        return NullWorkspace()
    log.info("workspace API: %s (target repo %s)", url, os.environ.get("TARGET_REPO") or "from the ToolServer's Secret")
    return WorkspaceClient(url)


def clone_relative(files: dict[str, str], project: str | None) -> dict[str, str]:
    """Setup files are clone-relative; a legacy `<project>/` prefix (the shared-workspace datasets) is tolerated."""
    out: dict[str, str] = {}
    prefix = f"{(project or '').strip('/')}/" if project else ""
    for path, content in (files or {}).items():
        p = str(path).lstrip("./")
        if prefix and p.startswith(prefix):
            p = p[len(prefix):]
        out[p] = str(content)
    return out
