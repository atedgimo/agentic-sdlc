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
        {"path": ..., "bytes": written, "created": True if the file did not exist}
    """
    try:
        target = safe_path(path)
    except WorkspaceError as exc:
        raise ToolError(str(exc)) from None
    if target.exists() and target.is_dir():
        raise ToolError(f"is a directory: {path!r}")
    created = not target.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8")
    target.write_bytes(data)
    return {"path": rel(target), "bytes": len(data), "created": created}
