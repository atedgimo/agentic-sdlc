"""list_files — show what is in the workspace (read-only)."""

import os

from mcp.types import ToolAnnotations

from core.errors import ToolError
from core.server import mcp
from core.workspace import IGNORED_DIRS, WorkspaceError, rel, safe_path


@mcp.tool(annotations=ToolAnnotations(title="List files", readOnlyHint=True))
def list_files(path: str = ".", max_depth: int = 3) -> list[str]:
    """List files and directories under a workspace path.

    Args:
        path: Directory relative to the workspace root (default: the root).
        max_depth: How many levels to descend (1 = direct children only).

    Returns:
        Sorted paths relative to the workspace root; directories end with "/".
        .git, __pycache__, .venv and similar are skipped.
    """
    try:
        base = safe_path(path, must_exist=True)
    except WorkspaceError as exc:
        raise ToolError(str(exc)) from None
    if not base.is_dir():
        raise ToolError(f"not a directory: {path!r}")

    entries: list[str] = []
    base_depth = len(base.parts)
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        depth = len(os.path.normpath(dirpath).split(os.sep)) - base_depth + 1
        for d in dirnames:
            entries.append(rel(base / os.path.relpath(os.path.join(dirpath, d), base)) + "/")
        for f in sorted(filenames):
            entries.append(rel(base / os.path.relpath(os.path.join(dirpath, f), base)))
        if depth >= max_depth:
            dirnames[:] = []  # stop descending
    return sorted(entries)
