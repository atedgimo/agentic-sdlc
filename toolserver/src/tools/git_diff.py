"""git_diff — read-only: what changed in a workspace git repository (the Testing agent's scope evidence)."""

from mcp.types import ToolAnnotations

from core import repo
from core.errors import ToolError
from core.server import mcp
from core.workspace import WorkspaceError


@mcp.tool(annotations=ToolAnnotations(title="Git diff", readOnlyHint=True, destructiveHint=False))
def git_diff(path: str = ".", base: str | None = None) -> dict:
    """Show what changed in a git repository inside the workspace: the unified diff of the working tree (including
    commits made since `base`) against `base`, the changed file list, and files that are new and not yet committed.

    Args:
        path: Repository directory relative to the workspace root, e.g. "tasks/<task-id>".
        base: Commit to compare against (the orchestrator names the accepted commit in the task); default: HEAD.

    Returns:
        {"project", "base", "head", "files": [{"status": "M|A|D", "path"}], "untracked": [paths], "diff": text, "truncated": bool}
    """
    try:
        return repo.diff(path, base)
    except (WorkspaceError, repo.GitError) as exc:
        raise ToolError(str(exc)) from None
