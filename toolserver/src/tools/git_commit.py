"""git_commit — stage everything in a workspace repo and commit."""

import os

from mcp.types import ToolAnnotations

from core.errors import ToolError
from core.server import mcp
from core.workspace import WorkspaceError, rel, run_cmd, safe_path

GIT_TIMEOUT_SECONDS = 30


def _git_env() -> dict[str, str]:
    name = os.environ.get("GIT_AUTHOR_NAME", "asdlc-coder")
    email = os.environ.get("GIT_AUTHOR_EMAIL", "coder@asdlc.local")
    return {
        "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email,
    }


@mcp.tool(annotations=ToolAnnotations(title="Git commit", destructiveHint=False))
def git_commit(message: str, path: str = ".") -> dict:
    """Stage all changes in a workspace git repository and create a commit.

    Args:
        message: Commit message (one line is fine).
        path: Repository directory relative to the workspace root, e.g. "sample-project".

    Returns:
        {"commit": short sha or null, "files": [changed files], "message": status text}
    """
    if not message.strip():
        raise ToolError("commit message must not be empty")
    try:
        repo = safe_path(path, must_exist=True)
    except WorkspaceError as exc:
        raise ToolError(str(exc)) from None
    if not (repo / ".git").exists():
        raise ToolError(f"{rel(repo)!r} is not a git repository")

    env = _git_env()
    add = run_cmd(["git", "add", "-A"], cwd=repo, timeout=GIT_TIMEOUT_SECONDS, env=env)
    if add.exit_code != 0:
        raise ToolError(f"git add failed: {add.output_tail}")
    staged = run_cmd(["git", "diff", "--cached", "--name-only"], cwd=repo, timeout=GIT_TIMEOUT_SECONDS, env=env)
    files = [f for f in staged.output_tail.splitlines() if f.strip()]
    if not files:
        return {"commit": None, "files": [], "message": "nothing to commit, working tree clean"}
    commit = run_cmd(["git", "commit", "-q", "-m", message], cwd=repo, timeout=GIT_TIMEOUT_SECONDS, env=env)
    if commit.exit_code != 0:
        raise ToolError(f"git commit failed: {commit.output_tail}")
    sha = run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo, timeout=GIT_TIMEOUT_SECONDS, env=env)
    return {"commit": sha.output_tail.strip(), "files": files, "message": f"committed {len(files)} file(s)"}
