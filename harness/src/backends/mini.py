"""Arm C — mini-swe-agent: one bash command per turn, no tools at all (step 15).

mini's own harness is what is under test, so its shipped `default.yaml` templates, its step/cost limits and its submit
protocol are used unchanged; only the *task text* is ours (the same text the orchestrator sends the real Coder). The
run produces no `write_file` / `run_pytest` / `git_commit` calls — `events.synthesize` reconstructs them from the
workspace afterwards, which is why every bash command and its raw output is recorded here.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Callable

import yaml

log = logging.getLogger(__name__)
DEFAULT_MODEL = os.environ.get("HARNESS_MODEL", "vertex_ai/gemini-2.5-flash")
DEFAULT_STEP_LIMIT = int(os.environ.get("MINI_STEP_LIMIT", "30"))
DEFAULT_COST_LIMIT = float(os.environ.get("MINI_COST_LIMIT", "0.50"))


class RecordingEnvironment:
    """Wraps mini's environment to keep every (command, raw output) pair — the input to event synthesis.

    Recording here rather than parsing mini's rendered observation messages keeps the transcript independent of its
    prompt templates (which are part of the harness under test and may change between versions)."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.transcript: list[dict[str, str]] = []

    def execute(self, action: dict[str, Any], cwd: str = "", **kwargs: Any) -> dict[str, Any]:
        command = action.get("command", "")
        try:
            out = self.inner.execute(action, cwd, **kwargs)
        except Exception as exc:  # mini raises Submitted from inside execute() on the submit command
            self.transcript.append({"command": command, "output": str(getattr(exc, "output", "") or "")})
            raise
        self.transcript.append({"command": command, "output": str(out.get("output", ""))})
        return out

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def _usage_of(messages: list[dict[str, Any]]) -> dict[str, int]:
    """Token usage summed over the run, from the litellm responses mini keeps on each assistant message."""
    usage = {"input": 0, "output": 0, "total": 0}
    for m in messages:
        u = ((m.get("extra") or {}).get("response") or {}).get("usage") or {}
        usage["input"] += int(u.get("prompt_tokens") or 0)
        usage["output"] += int(u.get("completion_tokens") or 0)
        usage["total"] += int(u.get("total_tokens") or 0)
    if not usage["total"]:
        usage["total"] = usage["input"] + usage["output"]
    return usage


def mini_config() -> dict[str, Any]:
    """mini-swe-agent's own shipped default configuration (its harness, unmodified)."""
    import minisweagent

    return yaml.safe_load((Path(minisweagent.package_dir) / "config" / "default.yaml").read_text())


def run(prompt: str, workdir: str, model_name: str | None = None, step_limit: int | None = None,
        cost_limit: float | None = None, model_factory: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Run one task with mini-swe-agent in `workdir`. Returns {transcript, final_text, usage, cost, steps, exit_status}."""
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.environments.local import LocalEnvironment

    cfg = mini_config()
    agent_cfg = dict(cfg.get("agent") or {})
    agent_cfg["step_limit"] = step_limit if step_limit is not None else DEFAULT_STEP_LIMIT
    agent_cfg["cost_limit"] = cost_limit if cost_limit is not None else DEFAULT_COST_LIMIT

    # Environment parity with the tool-based arms, NOT help with the task: the ToolServer's run_pytest always runs with
    # PYTHONPATH=<project> and PYTHONDONTWRITEBYTECODE=1 (toolserver/src/tools/run_pytest.py), so arms A and B get both
    # for free. Without them arm C would be measured on an import-path quirk of bare `pytest` rather than on its loop.
    env_cfg = dict(cfg.get("environment") or {})
    env_cfg["env"] = {**(env_cfg.get("env") or {}), "PYTHONPATH": workdir, "PYTHONDONTWRITEBYTECODE": "1"}
    env = RecordingEnvironment(LocalEnvironment(cwd=workdir, **env_cfg))
    if model_factory is not None:
        model = model_factory()
    else:
        from minisweagent.models.litellm_model import LitellmModel

        model = LitellmModel(model_name=model_name or DEFAULT_MODEL, **(cfg.get("model") or {}))

    agent = DefaultAgent(model, env, **agent_cfg)
    try:
        result = agent.run(task=prompt)
        exit_status, submission = str(result.get("exit_status") or ""), str(result.get("submission") or "")
    except Exception as exc:  # a limit, a provider error — the attempt still produced whatever is in the workspace
        log.warning("mini run ended with %s: %s", type(exc).__name__, exc)
        exit_status, submission = type(exc).__name__, ""

    final = submission or f"mini-swe-agent finished ({exit_status}) after {agent.n_calls} step(s)."
    return {"transcript": env.transcript, "final_text": final, "usage": _usage_of(agent.messages),
            "cost": float(getattr(agent, "cost", 0.0) or 0.0), "steps": int(getattr(agent, "n_calls", 0) or 0),
            "exit_status": exit_status}
