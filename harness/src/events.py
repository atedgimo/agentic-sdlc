"""Turn a harness run into the kagent-shaped A2A task the orchestrator already understands (step 15).

The orchestrator never parses model output: `a2a.history_to_events` reads the *structure* of an A2A task history, and
the gates and evaluators look at exactly three tool names — `write_file`, `run_pytest`, `git_commit`. A harness that
speaks those tools (Goose over our MCP ToolServer) reports them itself; a harness that only runs bash (mini-swe-agent)
reports none, so its effect is reconstructed from the workspace afterwards:

    write_file   one per path changed since the attempt's base commit  (git diff --numstat <base> + untracked files)
    run_pytest   one per pytest invocation in the transcript, parsed from its output (the LAST one is what the gate reads)
    git_commit   one per commit made since the base                    (git log <base>..HEAD)

Synthesis reports what the harness *did*, never what it should have done: no pytest in the transcript means no
run_pytest event, and the Coder gate then fails the attempt — that is the measurement, not a bug to paper over.
`canned.build_result` in the orchestrator is the reference shape this module reproduces.
"""

from __future__ import annotations

import re
import subprocess
import uuid
from typing import Any

MAX_OUTPUT_TAIL = 4000
# Build artefacts are never "written" by any harness: the ToolServer's tools cannot report them (there is no tool call
# for a .pyc) and its own list_files hides them (core/workspace.py: IGNORED_DIRS). Counting them as writes would charge
# arm C for running pytest at all and measure this reconstruction instead of the harness — so they are skipped here
# too. This is a parity rule for the MEASUREMENT; the gate itself is untouched.
IGNORED_DIRS = {".git", "__pycache__", ".venv", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules", ".tox"}
IGNORED_SUFFIXES = (".pyc", ".pyo", ".pyd", ".so", ".egg-info")
IGNORED_NAMES = {".coverage", ".DS_Store"}


def is_artifact(path: str) -> bool:
    """A generated file, not authored work (see IGNORED_DIRS)."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if any(p in IGNORED_DIRS for p in parts):
        return True
    name = parts[-1] if parts else path
    return name in IGNORED_NAMES or name.endswith(IGNORED_SUFFIXES)
# pytest's own summary line, e.g. "===== 2 failed, 3 passed in 0.04s =====" or "5 passed in 0.01s"
PYTEST_SUMMARY = re.compile(r"^=*\s*((?:\d+\s+\w+(?:,\s*)?)+)\s+in\s+[\d.]+s\s*=*$", re.MULTILINE)
PYTEST_NO_TESTS = re.compile(r"^=*\s*no tests ran(?: in [\d.]+s)?\s*=*$", re.MULTILINE | re.IGNORECASE)
PYTEST_CMD = re.compile(r"\b(pytest|py\.test)\b")
BAD_OUTCOMES = ("failed", "error", "errors")


def looks_like_pytest(command: str, output: str) -> bool:
    """A transcript step that actually ran pytest (the command names it and the output looks like a pytest report)."""
    if not PYTEST_CMD.search(command or ""):
        return False
    out = output or ""
    return bool(PYTEST_SUMMARY.search(out) or PYTEST_NO_TESTS.search(out) or "collected" in out or "ERROR" in out)


def parse_pytest(output: str) -> dict[str, Any]:
    """The `run_pytest` tool's response shape, reconstructed from raw pytest output.

    `passed` is true only for a run that reported outcomes and none of them are failures/errors — a run that collected
    nothing ("no tests ran") is NOT a pass, which is what the ToolServer's own tool reports too."""
    out = output or ""
    m = list(PYTEST_SUMMARY.finditer(out))
    if m:
        summary = " ".join(m[-1].group(1).split())
        passed = not any(bad in summary for bad in BAD_OUTCOMES)
    elif PYTEST_NO_TESTS.search(out):
        summary, passed = "no tests ran", False
    else:
        summary, passed = "pytest output not recognised", False
    return {"passed": passed, "exit_code": 0 if passed else 1, "summary": summary,
            "output_tail": out[-MAX_OUTPUT_TAIL:], "project": None}


class GitUnavailable(RuntimeError):
    """git could not read the workspace — the run cannot be measured (it must never look like an empty diff)."""


def _git(args: list[str], cwd: str, required: bool = False) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        if required:
            raise GitUnavailable(f"git {' '.join(args[:2])} failed in {cwd}: {(proc.stderr or '').strip()[:300]}")
        return ""
    return proc.stdout


def assert_readable(workdir: str) -> None:
    """Fail loudly before synthesis. A silent git failure once produced empty writes and a vacuous gate pass:
    the tests were green, nothing looked out of scope, and the harness had in fact edited files we could not see."""
    _git(["rev-parse", "HEAD"], workdir, required=True)


def changed_files(workdir: str, base: str) -> list[dict[str, Any]]:
    """Every path the attempt touched since `base`, committed or not: [{path, lines_added, lines_removed, created}]."""
    rows: list[dict[str, Any]] = []
    for line in _git(["diff", "--numstat", base, "--"], workdir, required=True).splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added, removed, path = parts
        if is_artifact(path.strip()):
            continue
        rows.append({"path": path.strip(),
                     "lines_added": 0 if added == "-" else int(added or 0),
                     "lines_removed": 0 if removed == "-" else int(removed or 0),
                     "created": False})
    tracked = {r["path"] for r in rows}
    for path in _git(["ls-files", "--others", "--exclude-standard"], workdir).splitlines():
        path = path.strip()
        if not path or path in tracked or is_artifact(path):
            continue
        try:
            with open(f"{workdir}/{path}", encoding="utf-8", errors="replace") as fh:
                n = sum(1 for _ in fh)
        except OSError:
            n = 0
        rows.append({"path": path, "lines_added": n, "lines_removed": 0, "created": True})
    return sorted(rows, key=lambda r: r["path"])


def commits_since(workdir: str, base: str) -> list[dict[str, Any]]:
    """[{commit, message, files}] for every commit the attempt made, oldest first."""
    out = _git(["log", f"{base}..HEAD", "--format=%h%x1f%s", "--reverse"], workdir)
    commits: list[dict[str, Any]] = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) != 2:
            continue
        sha, subject = parts
        files = [f for f in _git(["show", "--name-only", "--format=", sha], workdir).splitlines() if f.strip()]
        commits.append({"commit": sha.strip(), "message": subject.strip(), "files": files})
    return commits


def synthesize(workdir: str, base: str, project_dir: str, transcript: list[dict[str, str]],
               final_text: str, usage: dict[str, int] | None = None, state: str = "completed") -> dict[str, Any]:
    """A kagent-shaped A2A task for a bash-only run.

    workdir      the clone the harness worked in (absolute)
    base         the commit the attempt started from
    project_dir  how the orchestrator names that clone (e.g. "tasks/ab12cd34"); tool paths carry this prefix, exactly
                 as the real ToolServer tools report them, so the gate's files_allowed check sees comparable paths
    transcript   [{"command": str, "output": str}] in order — the harness's own steps
    """
    assert_readable(workdir)
    calls: list[tuple[str, dict[str, Any], Any]] = []
    prefix = (project_dir.rstrip("/") + "/") if project_dir else ""
    for row in changed_files(workdir, base):
        path = prefix + row["path"]
        calls.append(("write_file", {"path": path, "content": "<reconstructed from git>"},
                      {"path": path, "bytes": 0, "created": row["created"],
                       "lines_added": row["lines_added"], "lines_removed": row["lines_removed"]}))
    for step in transcript:
        if looks_like_pytest(step.get("command", ""), step.get("output", "")):
            resp = parse_pytest(step.get("output", ""))
            resp["project"] = project_dir or None
            calls.append(("run_pytest", {"path": project_dir or "."}, resp))
    for c in commits_since(workdir, base):
        calls.append(("git_commit", {"message": c["message"], "path": project_dir or "."},
                      {"commit": c["commit"], "files": c["files"], "message": f"committed {len(c['files'])} file(s)"}))
    return build_task(calls, final_text, usage=usage, state=state)


# ---- the kagent A2A shape (mirrors orchestrator/asdlc_orchestrator/canned.py: build_result) ----------------------
def _msg(role: str, parts: list[dict[str, Any]], usage: dict[str, int] | None = None) -> dict[str, Any]:
    m: dict[str, Any] = {"role": role, "kind": "message", "messageId": uuid.uuid4().hex, "parts": parts}
    if usage:
        m["metadata"] = {"kagent_usage_metadata": {"promptTokenCount": usage.get("input", 0),
                                                   "candidatesTokenCount": usage.get("output", 0),
                                                   "totalTokenCount": usage.get("total", 0)}}
    return m


def build_task(tool_calls: list[tuple[str, dict[str, Any], Any]], final: str, task_id: str | None = None,
               usage: dict[str, int] | None = None, state: str = "completed") -> dict[str, Any]:
    """One agent turn per tool call plus a final text turn — what kagent returns and what history_to_events reads.
    The whole run's token usage rides on the final turn (the orchestrator sums usage across llm events)."""
    history = [_msg("user", [{"kind": "text", "text": "task"}])]
    for i, (name, args, response) in enumerate(tool_calls):
        cid = f"call_{i}"
        history.append(_msg("agent", [{"kind": "data", "data": {"id": cid, "name": name, "args": args},
                                       "metadata": {"kagent_type": "function_call"}}]))
        history.append(_msg("agent", [{"kind": "data", "data": {"id": cid, "name": name, "response": response},
                                       "metadata": {"kagent_type": "function_response"}}]))
    history.append(_msg("agent", [{"kind": "text", "text": final or ""}], usage=usage))
    tid = task_id or uuid.uuid4().hex
    return {"id": tid, "contextId": f"ctx-{tid[:8]}", "status": {"state": state}, "history": history}
