"""git_log — read-only: the last commits of a workspace git repository."""

from mcp.types import ToolAnnotations

from core import repo
from core.errors import ToolError
from core.server import mcp
from core.workspace import WorkspaceError


@mcp.tool(annotations=ToolAnnotations(title="Git log", readOnlyHint=True, destructiveHint=False))
def git_log(path: str = ".", n: int = 10) -> list[dict]:
    """List the most recent commits of a git repository inside the workspace, newest first.

    Args:
        path: Repository directory relative to the workspace root, e.g. "tasks/<task-id>".
        n: How many commits (1–100, default 10).

    Returns:
        [{"sha": short sha, "author": name, "date": ISO-8601, "subject": first line}, ...]
    """
    try:
        return repo.log(path, n)
    except (WorkspaceError, repo.GitError) as exc:
        raise ToolError(str(exc)) from None
