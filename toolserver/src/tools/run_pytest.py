"""run_pytest — run the tests of a workspace project with a hard timeout."""

import re
import sys

from mcp.types import ToolAnnotations

from core.errors import ToolError
from core.server import mcp
from core.workspace import WorkspaceError, rel, run_cmd, safe_path

PYTEST_TIMEOUT_SECONDS = 120
_SUMMARY = re.compile(r"(\d+ (?:passed|failed|error|errors)[^\n]*)")


@mcp.tool(annotations=ToolAnnotations(title="Run pytest", readOnlyHint=False))
def run_pytest(path: str = ".", extra_args: list[str] | None = None) -> dict:
    """Run pytest on a project directory (or a single test file) inside the workspace.

    Args:
        path: Project directory or test file relative to the workspace root,
              e.g. "sample-project" or "sample-project/tests/test_calc.py".
        extra_args: Optional extra pytest arguments, e.g. ["-k", "divide"].

    Returns:
        {"passed": bool, "exit_code": int, "summary": "2 failed, 3 passed in 0.05s",
         "output_tail": last 8 KB of pytest output}
    """
    try:
        target = safe_path(path, must_exist=True)
    except WorkspaceError as exc:
        raise ToolError(str(exc)) from None
    project_dir = target if target.is_dir() else target.parent
    while project_dir.name == "tests" and project_dir.parent != project_dir:
        project_dir = project_dir.parent  # tests/ lives under the project root
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *(extra_args or []), str(target)]
    result = run_cmd(
        args,
        cwd=project_dir,
        timeout=PYTEST_TIMEOUT_SECONDS,
        env={"PYTHONPATH": str(project_dir), "PYTHONDONTWRITEBYTECODE": "1"},
    )
    match = _SUMMARY.findall(result.output_tail)
    summary = match[-1].strip() if match else ("timed out" if result.timed_out else "no summary line")
    return {
        "passed": result.exit_code == 0,
        "exit_code": result.exit_code,
        "project": rel(project_dir),
        "summary": summary,
        "output_tail": result.output_tail,
    }
