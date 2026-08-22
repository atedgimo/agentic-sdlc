"""Who answers a gated tool call: kagent decides WHAT pauses (`requireApproval` on the Agent); the orchestrator
decides WHO answers, per pipeline step (`tool_policy: {tool: human | auto | scope}`; unlisted tools → human).

    human : stop and ask the reviewer on the board
    auto  : approve immediately (an audit line records it)
    scope : write_file inside the work item's files_allowed / the step's artifact path → auto; anything else → human
"""

from __future__ import annotations

from typing import Any

from .gates import path_allowed
from .models import ToolRequest
from .registry import PipelineStep


def decide_tool(step: PipelineStep, ctx: dict[str, Any], req: ToolRequest) -> tuple[str, str]:
    """('auto' | 'human', why)."""
    mode = (step.tool_policy or {}).get(req.name, "human")
    if mode == "auto":
        return "auto", "policy auto"
    if mode == "scope":
        if req.name != "write_file":
            return "auto", "policy scope (not a write)"
        path = str(req.args.get("path") or "")
        allowed = list(ctx.get("files_allowed") or [])
        if ctx.get("artifact_path"):
            allowed.append(str(ctx["artifact_path"]))
        if path and path_allowed(path, allowed, ctx.get("project")):
            return "auto", f"in scope: {path}"
        return "human", f"outside the allowed files: {path or '?'}"
    return "human", "policy human"
