"""kagent's tool-approval (HITL) protocol as installed with kagent 0.9.12 — kept in ONE module on purpose
(upstream `main` already carries a newer "HITL extension" format; swapping means editing this file only).

Pause: when an agent calls a tool listed in the Agent CRD's `requireApproval`, the runtime's before_tool_callback
asks ADK for a confirmation. The A2A task then carries, in its last agent message, a `function_call` DataPart named
`adk_request_confirmation` whose `args.originalFunctionCall = {id, name, args}` is the real call; the part's metadata
has `kagent_type: function_call` and `kagent_is_long_running: true`, and the task state becomes `input-required`.

Resume: send a user message INTO THE SAME TASK (`taskId` + `contextId`) with a DataPart
`{"decision_type": "approve"}` or `{"decision_type": "reject", "rejection_reason": "…"}`. The runtime turns it into
the FunctionResponse ADK waits for; on reject the model is told "Tool call was rejected by user. Reason: …".
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from .models import ToolRequest

CONFIRMATION_CALL = "adk_request_confirmation"
META_TYPE = "kagent_type"
META_LONG_RUNNING = "kagent_is_long_running"
DECISION_KEY = "decision_type"
REASON_KEY = "rejection_reason"
PAUSED_STATE = "input-required"


def is_confirmation_call(part: dict[str, Any]) -> bool:
    return (part.get("kind") == "data"
            and (part.get("metadata") or {}).get(META_TYPE) == "function_call"
            and (part.get("data") or {}).get("name") == CONFIRMATION_CALL)


def is_confirmation_response(part: dict[str, Any]) -> bool:
    return (part.get("kind") == "data"
            and (part.get("metadata") or {}).get(META_TYPE) == "function_response"
            and (part.get("data") or {}).get("name") == CONFIRMATION_CALL)


def is_plumbing(part: dict[str, Any]) -> bool:
    """Synthetic HITL parts the engine must not count as the agent's tool work."""
    return is_confirmation_call(part) or is_confirmation_response(part)


def request_from_part(part: dict[str, Any]) -> ToolRequest:
    data = part.get("data") or {}
    args = data.get("args") or {}
    orig = args.get("originalFunctionCall") or {}
    return ToolRequest(confirmation_id=data.get("id"), call_id=orig.get("id"), name=orig.get("name") or "?",
                       args=orig.get("args") or {}, hint=(args.get("toolConfirmation") or {}).get("hint"))


def approval_requests(task: dict[str, Any]) -> list[ToolRequest]:
    """Confirmation requests in a task that have not been answered yet (oldest first)."""
    answered: set[str] = set()
    calls: list[tuple[str | None, ToolRequest]] = []
    messages = list(task.get("history") or [])
    status_msg = (task.get("status") or {}).get("message")
    if status_msg:
        messages.append(status_msg)
    for msg in messages:
        for part in msg.get("parts") or []:
            if is_confirmation_call(part):
                calls.append(((part.get("data") or {}).get("id"), request_from_part(part)))
            elif is_confirmation_response(part):
                answered.add((part.get("data") or {}).get("id"))
    seen: set[str | None] = set()
    out: list[ToolRequest] = []
    for cid, req in calls:
        if cid in answered or cid in seen:
            continue
        seen.add(cid)
        out.append(req)
    return out


def is_paused(task: dict[str, Any]) -> bool:
    return (task.get("status") or {}).get("state") == PAUSED_STATE


def decision_part(approve: bool, reason: str | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {DECISION_KEY: "approve" if approve else "reject"}
    if not approve and reason:
        data[REASON_KEY] = reason
    return {"kind": "data", "data": data}


def decision_message(task_id: str, context_id: str | None, approve: bool, reason: str | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"role": "user", "kind": "message", "messageId": str(uuid.uuid4()), "taskId": task_id,
                           "parts": [decision_part(approve, reason)]}
    if context_id:
        msg["contextId"] = context_id
    return msg


def args_digest(args: dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()[:12]
