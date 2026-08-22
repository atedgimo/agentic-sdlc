"""A2A client + the mapping from an A2A Task (kagent flavour) to plain events.

The orchestrator never parses model output; it only reads the *structure* of the
A2A task history (tool calls, tool responses, text turns, usage metadata) that
kagent attaches to every agent message.

Event shapes produced by `history_to_events`:
    {"type": "user",  "text": str}
    {"type": "llm",   "turn": int, "usage": {...} | None, "text": str | None, "calls": [{"id","name","args"}]}
    {"type": "tool",  "id": str, "name": str, "args": dict, "response": Any}
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Awaitable, Callable

import httpx

from . import hitl

AGENT_CARD_PATH = ".well-known/agent-card.json"
Progress = Callable[[dict[str, Any]], Awaitable[None]]
STREAM_TOOL_ECHO = {"run_pytest", "git_commit"}  # tools whose *result* is worth a second status line
log = logging.getLogger(__name__)


class A2AError(RuntimeError):
    """The A2A endpoint answered with a JSON-RPC error or an unusable payload."""


def _message_send_payload(text: str, blocking: bool) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "kind": "message",
                "messageId": str(uuid.uuid4()),
                "parts": [{"kind": "text", "text": text}],
            },
            "configuration": {"blocking": blocking},
        },
    }


def _message_stream_payload(text: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "message/stream",
        "params": {"message": {"role": "user", "kind": "message", "messageId": str(uuid.uuid4()), "parts": [{"kind": "text", "text": text}]}},
    }


def _message_of(event: dict[str, Any]) -> dict[str, Any] | None:
    """The Message carried by a stream event (status-update → status.message; a bare message → itself)."""
    if event.get("kind") == "status-update":
        return (event.get("status") or {}).get("message")
    if event.get("kind") == "message":
        return event
    return None


def _tool_updates(msg: dict[str, Any], pending: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Tool events from one streamed agent message: every function_call as it appears (response still None) and,
    for tools whose result matters on a status line, the function_response once it arrives. A kagent confirmation
    request (the run is pausing for a human) becomes an {"type": "approval", ...} event instead."""
    out: list[dict[str, Any]] = []
    for p in msg.get("parts", []):
        if hitl.is_confirmation_call(p):
            req = hitl.request_from_part(p)
            out.append({"type": "approval", "name": req.name, "args": req.args, "hint": req.hint})
            continue
        if hitl.is_confirmation_response(p):
            continue
        ktype = (p.get("metadata") or {}).get("kagent_type")
        if p.get("kind") != "data" or ktype not in ("function_call", "function_response"):
            continue
        d = p.get("data") or {}
        if ktype == "function_call":
            ev = {"type": "tool", "id": d.get("id"), "name": d.get("name"), "args": d.get("args", {}), "response": None}
            pending[d.get("id") or f"{d.get('name')}#{len(pending)}"] = ev
            out.append(ev)
        else:
            ev = pending.pop(d["id"]) if d.get("id") in pending else None
            if ev is None:
                for k, v in list(pending.items()):
                    if v["name"] == d.get("name"):
                        ev = pending.pop(k)
                        break
            if ev is not None:
                ev["response"] = normalize_tool_response(d.get("response"))
                if ev["name"] in STREAM_TOOL_ECHO:
                    out.append(ev)
    return out


def _unwrap(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise A2AError(f"unexpected A2A response type: {type(body).__name__}")
    if "error" in body:
        raise A2AError(f"A2A error: {body['error']}")
    result = body.get("result")
    if not isinstance(result, dict):
        raise A2AError("A2A response has no result object")
    return result


class A2AClient:
    """Minimal async JSON-RPC client for one agent's A2A endpoint."""

    def __init__(self, base_url: str, timeout: float = 300.0, client: httpx.AsyncClient | None = None):
        self.base_url = base_url if base_url.endswith("/") else base_url + "/"
        self.timeout = timeout
        self._client = client

    async def agent_card(self) -> dict[str, Any]:
        async with self._session(timeout=10.0) as s:
            r = await s.get(self.base_url + AGENT_CARD_PATH)
            r.raise_for_status()
            return r.json()

    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]:
        """Send one user message; with blocking=True the full Task (incl. history) comes back."""
        async with self._session(timeout=self.timeout) as s:
            r = await s.post(self.base_url, json=_message_send_payload(text, blocking))
            r.raise_for_status()
            return _unwrap(r.json())

    async def send_task_live(self, text: str, on_progress: Progress | None = None, timeout: float = 900.0) -> dict[str, Any]:
        """A2A `message/stream`: the agent's status updates arrive as they happen (each tool call → `on_progress`) and
        the stream ends when the run ends — whatever the task's state (kagent leaves a task `working` when the agent
        finishes without a final text, so never wait for a terminal state). The full Task is then read with `tasks/get`.
        Trouble before a task exists propagates (the caller falls back to the blocking send); later trouble re-attaches
        with `tasks/resubscribe` and, as a last resort, returns whatever `tasks/get` holds."""
        seen: dict[str, Any] = {"task_id": None}
        pending: dict[str, dict[str, Any]] = {}
        deadline = time.monotonic() + timeout
        async with self._session(timeout=self.timeout) as s:
            try:
                await asyncio.wait_for(self._consume_stream(s, _message_stream_payload(text), seen, pending, on_progress), timeout)
            except Exception as exc:
                if not seen["task_id"]:
                    raise A2AError(f"message/stream failed before a task was created: {exc}") from exc
                log.warning("A2A stream for task %s broke (%s) — re-attaching", seen["task_id"], exc)
                for _ in range(2):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        payload = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tasks/resubscribe", "params": {"id": seen["task_id"]}}
                        await asyncio.wait_for(self._consume_stream(s, payload, seen, pending, on_progress), remaining)
                        break
                    except Exception as exc2:
                        log.warning("tasks/resubscribe for %s failed (%s)", seen["task_id"], exc2)
                        await asyncio.sleep(2)
            r = await s.post(self.base_url, json={"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tasks/get", "params": {"id": seen["task_id"]}})
            r.raise_for_status()
            return _unwrap(r.json())

    async def resume_task_live(self, task_id: str, context_id: str | None, approve: bool, reason: str | None = None,
                               on_progress: Progress | None = None, timeout: float = 900.0) -> dict[str, Any]:
        """Answer a paused (input-required) task: `message/stream` INTO THE SAME TASK with kagent's decision
        DataPart; streams the rest of the run like send_task_live and returns the final Task."""
        payload = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/stream",
                   "params": {"message": hitl.decision_message(task_id, context_id, approve, reason)}}
        seen: dict[str, Any] = {"task_id": task_id}
        pending: dict[str, dict[str, Any]] = {}
        async with self._session(timeout=self.timeout) as s:
            try:
                await asyncio.wait_for(self._consume_stream(s, payload, seen, pending, on_progress), timeout)
            except Exception as exc:
                log.warning("A2A resume stream for task %s broke (%s) — reading the task", task_id, exc)
            r = await s.post(self.base_url, json={"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tasks/get", "params": {"id": task_id}})
            r.raise_for_status()
            return _unwrap(r.json())

    async def resume_task(self, task_id: str, context_id: str | None, approve: bool, reason: str | None = None) -> dict[str, Any]:
        """Blocking counterpart of resume_task_live (message/send with blocking=true)."""
        payload = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send",
                   "params": {"message": hitl.decision_message(task_id, context_id, approve, reason), "configuration": {"blocking": True}}}
        async with self._session(timeout=self.timeout) as s:
            r = await s.post(self.base_url, json=payload)
            r.raise_for_status()
            return _unwrap(r.json())

    async def _consume_stream(self, s: httpx.AsyncClient, payload: dict[str, Any], seen: dict[str, Any],
                              pending: dict[str, dict[str, Any]], on_progress: Progress | None) -> None:
        async with s.stream("POST", self.base_url, json=payload, headers={"accept": "text/event-stream"}) as r:
            r.raise_for_status()
            ctype = r.headers.get("content-type", "")
            if "text/event-stream" not in ctype:
                raise A2AError(f"streaming not supported here (content-type {ctype!r})")
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                body = json.loads(line[5:].strip() or "{}")
                if "error" in body:
                    raise A2AError(f"A2A error: {body['error']}")
                ev = body.get("result") or {}
                seen["task_id"] = seen["task_id"] or (ev.get("id") if ev.get("kind") == "task" else ev.get("taskId"))
                msg = _message_of(ev)
                if msg and msg.get("role") == "agent" and on_progress:
                    for tool_ev in _tool_updates(msg, pending):
                        await on_progress(tool_ev)
                if ev.get("kind") == "status-update" and ev.get("final") is True:
                    return

    def _session(self, timeout: float):
        if self._client is not None:
            return _Borrowed(self._client)
        return httpx.AsyncClient(timeout=timeout)


class _Borrowed:
    """Async context manager that hands out an externally owned client without closing it."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def __aenter__(self) -> httpx.AsyncClient:
        return self.client

    async def __aexit__(self, *exc: object) -> None:
        return None


def send_task_sync(base_url: str, text: str, timeout: float = 300.0) -> dict[str, Any]:
    """Blocking helper for scripts (experiments/)."""
    url = base_url if base_url.endswith("/") else base_url + "/"
    r = httpx.post(url, json=_message_send_payload(text, True), timeout=timeout)
    r.raise_for_status()
    return _unwrap(r.json())


# ---------------------------------------------------------------------------
# Pure mapping: A2A Task → events (unit-tested on a real fixture, no network)
# ---------------------------------------------------------------------------
def history_to_events(task: dict[str, Any]) -> list[dict[str, Any]]:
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
        calls: list[dict[str, Any]] = []
        responses: list[dict[str, Any]] = []
        texts: list[str] = []
        for p in parts:
            if hitl.is_plumbing(p):  # kagent's adk_request_confirmation call/response: HITL plumbing, not tool work
                continue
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
                ev["response"] = normalize_tool_response(r.get("response"))
    return events


def normalize_tool_response(resp: Any) -> Any:
    """MCP tool results arrive as {"content": [{"type": "text", "text": "<json>"}], "structuredContent": {...},
    "isError": bool}. Return the structured payload when present (or the parsed text), else the raw value."""
    if not isinstance(resp, dict):
        return resp
    if isinstance(resp.get("structuredContent"), dict):
        return resp["structuredContent"]
    content = resp.get("content")
    if isinstance(content, list) and content:
        texts = [c.get("text") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        if texts:
            joined = "\n".join(t for t in texts if t)
            try:
                return json.loads(joined)
            except (ValueError, TypeError):
                return joined
    return resp


def _usage(u: dict[str, Any] | None) -> dict[str, int] | None:
    if not u:
        return None
    out = {
        "input": int(u.get("promptTokenCount", 0)),
        "output": int(u.get("candidatesTokenCount", 0)),
        "total": int(u.get("totalTokenCount", 0)),
    }
    if u.get("thoughtsTokenCount"):
        out["reasoning"] = int(u["thoughtsTokenCount"])
    return out


def final_text(task: dict[str, Any]) -> str:
    """The agent's last text turn; for failed tasks kagent may put the error in status.message instead."""
    texts = [
        p.get("text", "")
        for m in task.get("history", [])
        if m.get("role") == "agent"
        for p in m.get("parts", [])
        if p.get("kind") == "text" and p.get("text")
    ]
    if texts:
        return texts[-1]
    status_msg = (task.get("status") or {}).get("message") or {}
    return " ".join(p.get("text", "") for p in status_msg.get("parts", []) if p.get("kind") == "text").strip()


def summarize(events: list[dict[str, Any]]) -> dict[str, Any]:
    llm = [e for e in events if e["type"] == "llm"]
    tools = [e for e in events if e["type"] == "tool"]
    usage = {"input": 0, "output": 0, "total": 0}
    for e in llm:
        for k in usage:
            usage[k] += (e["usage"] or {}).get(k, 0)
    writes = sorted({str(t["args"].get("path")) for t in tools if t["name"] == "write_file" and (t.get("args") or {}).get("path")})
    commits = [t["response"]["commit"] for t in tools
               if t["name"] == "git_commit" and isinstance(t.get("response"), dict) and t["response"].get("commit")]
    diffstat: dict[str, list[int]] = {}
    for t in tools:
        resp = t.get("response")
        if t["name"] == "write_file" and isinstance(resp, dict) and ("lines_added" in resp or "lines_removed" in resp):
            path = str(resp.get("path") or (t.get("args") or {}).get("path") or "")
            cur = diffstat.setdefault(path, [0, 0])
            cur[0] += int(resp.get("lines_added") or 0)
            cur[1] += int(resp.get("lines_removed") or 0)
    return {"llm_turns": len(llm), "tool_calls": len(tools), "tools": sorted({t["name"] for t in tools}), "usage": usage,
            "writes": writes, "commits": commits, "diffstat": diffstat}
