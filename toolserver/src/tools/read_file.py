"""read_file — return the text of one workspace file (read-only)."""

from mcp.types import ToolAnnotations

from core.errors import ToolError
from core.server import mcp
from core.workspace import MAX_READ_BYTES, WorkspaceError, safe_path


@mcp.tool(annotations=ToolAnnotations(title="Read file", readOnlyHint=True))
def read_file(path: str) -> str:
    """Read a UTF-8 text file from the workspace.

    Args:
        path: File path relative to the workspace root, e.g. "sample-project/calc.py".

    Returns:
        The file content. Files larger than 200 KB are refused.
    """
    try:
        target = safe_path(path, must_exist=True)
    except WorkspaceError as exc:
        raise ToolError(str(exc)) from None
    if not target.is_file():
        raise ToolError(f"not a file: {path!r}")
    size = target.stat().st_size
    if size > MAX_READ_BYTES:
        raise ToolError(f"file too large ({size} bytes > {MAX_READ_BYTES})")
    return target.read_text(encoding="utf-8", errors="replace")
