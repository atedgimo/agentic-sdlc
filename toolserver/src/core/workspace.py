"""Workspace helpers shared by every tool.

All tools operate on files under ONE directory, the *workspace*:
  * in-cluster it is the mounted volume  /workspace   (env WORKSPACE)
  * in tests it is a temporary directory (tests set WORKSPACE)

Paths coming from the model are always interpreted relative to that root and
anything that resolves outside of it (".." or symlink tricks) is rejected.
This is the Coder agent's "narrow decision space" enforced in code, not prompt.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

DEFAULT_WORKSPACE = "/workspace"
IGNORED_DIRS = {".git", "__pycache__", ".venv", ".pytest_cache", "node_modules"}
MAX_READ_BYTES = 200 * 1024  # read_file refuses bigger files
MAX_OUTPUT_BYTES = 8 * 1024  # command output is trimmed to its last 8 KB


class WorkspaceError(ValueError):
    """A path is outside the workspace or does not exist."""


def workspace_root() -> Path:
    """Absolute, symlink-resolved workspace root (creates nothing)."""
    return Path(os.environ.get("WORKSPACE", DEFAULT_WORKSPACE)).resolve()


def safe_path(relative: str, *, must_exist: bool = False) -> Path:
    """Resolve `relative` inside the workspace.

    Raises WorkspaceError if the resolved path escapes the root (or, with
    must_exist=True, if it is missing). Absolute paths are accepted only when
    they already point inside the root.
    """
    root = workspace_root()
    candidate = root if relative in ("", ".") else (
        Path(relative) if Path(relative).is_absolute() else root / relative
    )
    resolved = candidate.resolve()  # follows symlinks on the existing prefix
    try:
        resolved.relative_to(root)
    except ValueError:
        raise WorkspaceError(f"path escapes the workspace: {relative!r}") from None
    if must_exist and not resolved.exists():
        raise WorkspaceError(f"no such file or directory: {relative!r}")
    return resolved


def rel(path: Path) -> str:
    """Path relative to the workspace root, as a string ('.' for the root)."""
    r = path.relative_to(workspace_root())
    return str(r) if str(r) else "."


def tail(text: str, limit: int = MAX_OUTPUT_BYTES) -> str:
    """Last `limit` bytes of `text` (prefixed with '…' when trimmed)."""
    data = text.encode("utf-8", errors="replace")
    if len(data) <= limit:
        return text
    return "…" + data[-limit:].decode("utf-8", errors="replace")


@dataclass
class CommandResult:
    exit_code: int
    output_tail: str
    timed_out: bool


def run_cmd(args: list[str], cwd: Path, timeout: int, env: dict[str, str] | None = None) -> CommandResult:
    """Run a command with a hard timeout; never raises for non-zero exit."""
    full_env = {**os.environ, **(env or {})}
    try:
        proc = subprocess.run(args, cwd=cwd, env=full_env, capture_output=True, text=True, timeout=timeout)
        return CommandResult(proc.returncode, tail((proc.stdout or "") + (proc.stderr or "")), False)
    except subprocess.TimeoutExpired as exc:
        parts = []
        for chunk in (exc.stdout, exc.stderr):
            if isinstance(chunk, bytes):
                chunk = chunk.decode("utf-8", errors="replace")
            parts.append(chunk or "")
        return CommandResult(124, tail("".join(parts) + f"\n[timed out after {timeout}s]"), True)
