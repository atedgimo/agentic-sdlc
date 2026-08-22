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
import time
import uuid
from typing import Any, Awaitable, Callable

import httpx

AGENT_CARD_PATH = ".well-known/agent-card.json"
TERMINAL_STATES = {"completed", "failed", "canceled", "cancelled", "rejected"}
Progress = Callable[[dict[str, Any]], Awaitable[None]]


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

    async def send_task_live(self, text: str, on_progress: Progress | None = None, poll_interval: float = 2.0,
                             timeout: float = 900.0) -> dict[str, Any]:
        """message/send without blocking, then tasks/get every `poll_interval` s; every tool call that appears
        in the growing history is handed to `on_progress` (live status). Returns the final Task."""
        async with self._session(timeout=self.timeout) as s:
            r = await s.post(self.base_url, json=_message_send_payload(text, blocking=False))
            r.raise_for_status()
            result = _unwrap(r.json())
            task_id = result.get("id")
            seen = 0
            deadline = time.monotonic() + timeout
            while True:
                events = history_to_events(result)
                tools = [e for e in events if e["type"] == "tool"]
                for e in tools[seen:]:
                    if on_progress:
                        await on_progress(e)
                seen = len(tools)
                state = (result.get("status") or {}).get("state")
                if state in TERMINAL_STATES or not task_id:
                    return result
                if time.monotonic() > deadline:
                    raise A2AError(f"agent task {task_id} still {state!r} after {timeout:.0f}s")
                await asyncio.sleep(poll_interval)
                r = await s.post(self.base_url, json={"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tasks/get", "params": {"id": task_id}})
                r.raise_for_status()
                result = _unwrap(r.json())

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
    return {"llm_turns": len(llm), "tool_calls": len(tools), "tools": sorted({t["name"] for t in tools}), "usage": usage}
