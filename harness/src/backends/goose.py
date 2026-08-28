"""Arm B — Goose, wired to OUR ToolServer over MCP: the same five tools the Coder has (step 15).

Arm B exists to separate two questions arm C cannot: *is their agent loop better?* from *what does an unconstrained
harness cost us?* So the tool surface is held constant — `list_files`, `read_file`, `write_file`, `run_pytest`,
`git_commit`, the same MCP server, the same workspace — and only Goose's loop and prompting replace ours.

Because Goose calls those tools for real, no reconstruction is needed: `goose run --output-format stream-json` emits
one NDJSON line per message with `toolRequest` (name + arguments) and `toolResponse` (the MCP result), correlated by
id, plus a final `complete` line with token counts. Those map straight onto the events the gates read.

Verified against goose 1.48.0. Two facts drive the code below:
  * platform extensions must be disabled explicitly or Goose injects a dozen of its own tools next to ours;
  * an UNREACHABLE MCP server is not fatal — Goose exits 0 and answers with no tools at all. That would look like a
    harness that simply did nothing, so the endpoint is probed first and a toolless run is reported as an error.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)
EXTENSION = "toolserver"                     # tools arrive namespaced <extension>__<tool>
TOOLS = ["list_files", "read_file", "write_file", "run_pytest", "git_commit"]
PLATFORM_EXTENSIONS = ["developer", "chatrecall", "scheduler", "summarize", "orchestrator", "tom", "summon", "skills",
                       "analyze", "apps", "todo", "code_execution", "extensionmanager"]
MCP_URL = os.environ.get("TOOLSERVER_MCP_URL", "http://toolserver:3000/mcp")
MODEL = os.environ.get("GOOSE_MODEL", "gemini-2.5-flash")
PROVIDER = os.environ.get("GOOSE_PROVIDER", "gcp_vertex_ai")
STEP_LIMIT = int(os.environ.get("GOOSE_STEP_LIMIT", "30"))
TIMEOUT = int(os.environ.get("GOOSE_TIMEOUT_SECONDS", "900"))


def config(mcp_url: str = MCP_URL) -> dict[str, Any]:
    """Goose's config.yaml: our MCP server with an exact tool allowlist, every bundled extension off."""
    # Goose reads GCP_PROJECT_ID / GCP_LOCATION for Vertex — NOT litellm's VERTEXAI_* names (verified against 1.48:
    # without them it exits 1 with "Configuration value not found: GCP_PROJECT_ID"). Both are fed from one setting.
    project = os.environ.get("GCP_PROJECT_ID") or os.environ.get("VERTEXAI_PROJECT", "")
    location = os.environ.get("GCP_LOCATION") or os.environ.get("VERTEXAI_LOCATION", "us-central1")
    return {
        "GOOSE_PROVIDER": PROVIDER,
        "GOOSE_MODEL": MODEL,
        "GCP_PROJECT_ID": project,
        "GCP_LOCATION": location,
        "GOOSE_MODE": "auto",                # no interactive tool approval — the orchestrator's gate is the check
        "extensions": {
            EXTENSION: {"type": "streamable_http", "name": EXTENSION, "uri": mcp_url,
                        "enabled": True, "timeout": 300, "available_tools": list(TOOLS)},
            **{name: {"type": "platform", "name": name, "enabled": False} for name in PLATFORM_EXTENSIONS},
        },
    }


def write_config(home: str, mcp_url: str = MCP_URL) -> Path:
    path = Path(home) / ".config" / "goose" / "config.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config(mcp_url), sort_keys=False))
    return path


def probe_mcp(url: str = MCP_URL, timeout: float = 10.0) -> None:
    """Fail loudly if the MCP server is not there — Goose would otherwise finish happily with no tools (exit 0)."""
    req = urllib.request.Request(url, method="POST", data=json.dumps(
        {"jsonrpc": "2.0", "id": "probe", "method": "initialize",
         "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "probe", "version": "0"}}}
    ).encode(), headers={"content-type": "application/json", "accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status >= 400:
                raise RuntimeError(f"MCP server {url} answered HTTP {r.status}")
    except urllib.error.HTTPError as exc:
        if exc.code >= 500:
            raise RuntimeError(f"MCP server {url} answered HTTP {exc.code}") from None
    except Exception as exc:
        raise RuntimeError(f"MCP server {url} unreachable ({type(exc).__name__}: {exc}) — Goose would run toolless") from None


def parse_stream(stdout: str) -> dict[str, Any]:
    """NDJSON from `--output-format stream-json` → (tool_calls, final text, usage).

    A `toolRequest` carries {name, arguments}; the matching `toolResponse` carries the MCP result, which the
    orchestrator's `normalize_tool_response` already knows how to unwrap. Names lose the `<extension>__` prefix so the
    gates see `write_file`, not `toolserver__write_file`."""
    pending: dict[str, list[Any]] = {}
    order: list[str] = []
    texts: list[str] = []
    usage = {"input": 0, "output": 0, "total": 0}
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("type") == "complete":
            usage = {"input": int(row.get("input_tokens") or 0), "output": int(row.get("output_tokens") or 0),
                     "total": int(row.get("total_tokens") or 0)}
            continue
        msg = row.get("message") or {}
        for part in msg.get("content") or []:
            kind = part.get("type")
            if kind == "toolRequest":
                call = ((part.get("toolCall") or {}).get("value")) or {}
                name = str(call.get("name") or "")
                short = name.split("__", 1)[1] if "__" in name else name
                cid = str(part.get("id") or f"call_{len(order)}")
                pending[cid] = [short, call.get("arguments") or {}, None]
                order.append(cid)
            elif kind == "toolResponse":
                cid = str(part.get("id") or "")
                if cid in pending:
                    pending[cid][2] = (part.get("toolResult") or {}).get("value")
            elif kind == "text" and part.get("text") and msg.get("role") == "assistant":
                texts.append(str(part["text"]))
    tool_calls = [(pending[c][0], pending[c][1], pending[c][2]) for c in order]
    return {"tool_calls": tool_calls, "final_text": "\n".join(texts).strip(), "usage": usage}


def run(prompt: str, workdir: str, project_dir: str, mcp_url: str | None = None,
        runner: Any = None) -> dict[str, Any]:
    """Run one task with Goose against our ToolServer. Returns {tool_calls, final_text, usage, steps, exit_status}."""
    url = mcp_url or MCP_URL
    home = os.environ.get("GOOSE_HOME", "/tmp/goose-home")
    write_config(home, url)
    probe_mcp(url)

    cmd = ["goose", "run", "--no-session", "-t", prompt, "--max-turns", str(STEP_LIMIT), "--output-format", "stream-json"]
    env = {**os.environ, "HOME": home, "GOOSE_DISABLE_KEYRING": "1"}
    run_fn = runner or (lambda: subprocess.run(cmd, cwd=workdir, env=env, capture_output=True, text=True, timeout=TIMEOUT))
    try:
        proc = run_fn()
        stdout, returncode, stderr = proc.stdout, proc.returncode, proc.stderr
    except subprocess.TimeoutExpired as exc:
        stdout, returncode, stderr = (exc.stdout or ""), 124, "goose timed out"
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")

    parsed = parse_stream(stdout)
    if not parsed["tool_calls"]:
        # Goose exits 0 when its MCP server is missing; a run with no tool call at all is a broken arm, not a result.
        raise RuntimeError(f"Goose made no tool call (exit {returncode}) — MCP {url} reachable but no tools used. "
                           f"stderr: {(stderr or '')[-400:]}")
    return {"tool_calls": parsed["tool_calls"], "final_text": parsed["final_text"] or "Goose finished.",
            "usage": parsed["usage"], "transcript": [], "steps": len(parsed["tool_calls"]),
            "cost": None, "exit_status": "completed" if returncode == 0 else f"exit {returncode}"}
