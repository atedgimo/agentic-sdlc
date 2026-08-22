"""write_file — create or overwrite one workspace file."""

from mcp.types import ToolAnnotations

from core.errors import ToolError
from core.server import mcp
from core.workspace import WorkspaceError, rel, safe_path


@mcp.tool(annotations=ToolAnnotations(title="Write file", destructiveHint=True))
def write_file(path: str, content: str) -> dict:
    """Write the full content of a text file (creating parent directories).

    Always send the COMPLETE new file content — this replaces the file.

    Args:
        path: File path relative to the workspace root, e.g. "sample-project/calc.py".
        content: The entire new content of the file.

    Returns:
        {"path": ..., "bytes": written, "created": True if the file did not exist,
         "lines_added": n, "lines_removed": n}  (the diff against the previous content; a new file is all added)
    """
    try:
        target = safe_path(path)
    except WorkspaceError as exc:
        raise ToolError(str(exc)) from None
    if target.exists() and target.is_dir():
        raise ToolError(f"is a directory: {path!r}")
    created = not target.exists()
    before = "" if created else target.read_text(encoding="utf-8", errors="replace")
    target.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8")
    target.write_bytes(data)
    added, removed = diffstat(before, content)
    return {"path": rel(target), "bytes": len(data), "created": created, "lines_added": added, "lines_removed": removed}


def diffstat(before: str, after: str) -> tuple[int, int]:
    """(lines added, lines removed) between two texts — what the triage screen shows per attempt."""
    import difflib

    added = removed = 0
    for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return added, removed
