"""Unit tests for the ASDLC ToolServer tools (run on the host: `uv run pytest`).

They load the real server (so tool discovery is exercised) and call each tool's
underlying function against a temporary workspace.
"""

import shutil
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from core.errors import ToolError  # noqa: E402
from core.server import DynamicMCPServer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "seed" / "sample-project"
EXPECTED_TOOLS = {"list_files", "read_file", "write_file", "run_pytest", "git_commit", "git_diff", "git_log"}


@pytest.fixture(scope="module")
def tools() -> dict:
    server = DynamicMCPServer(name="test-toolserver", tools_dir="src/tools")
    server.load_tools()
    return server.get_tools_sync()


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("WORKSPACE", str(tmp_path))
    return tmp_path


def test_all_tools_discovered(tools: dict) -> None:
    assert set(tools) == EXPECTED_TOOLS


def test_write_then_read_roundtrip(tools: dict, workspace: Path) -> None:
    out = tools["write_file"].fn("a/b/hello.txt", "hi there\n")
    assert out == {"path": "a/b/hello.txt", "bytes": 9, "created": True, "lines_added": 1, "lines_removed": 0}
    assert tools["read_file"].fn("a/b/hello.txt") == "hi there\n"
    again = tools["write_file"].fn("a/b/hello.txt", "x")
    assert again["created"] is False and (again["lines_added"], again["lines_removed"]) == (1, 1)


def test_write_file_reports_a_diffstat(tools: dict, workspace: Path) -> None:
    tools["write_file"].fn("calc.py", "a\nb\nc\n")
    out = tools["write_file"].fn("calc.py", "a\nB\nc\nd\ne\n")  # one line changed (+1/−1), two added
    assert (out["lines_added"], out["lines_removed"]) == (3, 1)


@pytest.mark.parametrize("bad", ["../escape.txt", "/etc/passwd", "a/../../escape.txt"])
def test_paths_outside_workspace_are_rejected(tools: dict, workspace: Path, bad: str) -> None:
    with pytest.raises(ToolError, match="escapes the workspace"):
        tools["write_file"].fn(bad, "nope")
    with pytest.raises(ToolError):
        tools["read_file"].fn(bad)


def test_symlink_escape_is_rejected(tools: dict, workspace: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    (workspace / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ToolError, match="escapes the workspace"):
        tools["write_file"].fn("link/x.txt", "nope")


def test_list_files_skips_git_and_respects_depth(tools: dict, workspace: Path) -> None:
    (workspace / "p" / "tests").mkdir(parents=True)
    (workspace / "p" / ".git").mkdir()
    (workspace / "p" / "calc.py").write_text("x = 1\n")
    (workspace / "p" / "tests" / "test_x.py").write_text("def test_x(): pass\n")
    assert tools["list_files"].fn(".") == ["p/", "p/calc.py", "p/tests/", "p/tests/test_x.py"]
    assert tools["list_files"].fn("p", max_depth=1) == ["p/calc.py", "p/tests/"]
    with pytest.raises(ToolError):
        tools["list_files"].fn("missing")


def test_run_pytest_fails_then_passes_after_fix(tools: dict, workspace: Path) -> None:
    shutil.copytree(SEED, workspace / "sample-project")
    first = tools["run_pytest"].fn("sample-project")
    assert first["passed"] is False and first["exit_code"] != 0
    assert "2 failed" in first["summary"] and "3 passed" in first["summary"]

    fixed = (SEED / "calc.py").read_text() + (
        "\n\ndef multiply(a, b):\n    return a * b\n"
    )
    fixed = fixed.replace("    return a / b", "    if b == 0:\n        raise ValueError('division by zero')\n    return a / b")
    tools["write_file"].fn("sample-project/calc.py", fixed)
    second = tools["run_pytest"].fn("sample-project/tests/test_calc.py")
    assert second["passed"] is True and second["summary"].startswith("5 passed")
    assert second["project"] == "sample-project"


def test_git_commit_creates_commit_then_reports_clean(tools: dict, workspace: Path) -> None:
    repo = workspace / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    tools["write_file"].fn("repo/f.py", "print('x')\n")
    out = tools["git_commit"].fn("add f", "repo")
    assert out["files"] == ["f.py"] and out["commit"]
    again = tools["git_commit"].fn("nothing", "repo")
    assert again == {"commit": None, "files": [], "message": "nothing to commit, working tree clean"}
    with pytest.raises(ToolError, match="not a git repository"):
        tools["git_commit"].fn("msg", ".")


def test_seed_script_is_idempotent_and_force_resets(workspace: Path) -> None:
    env = {"WORKSPACE": str(workspace), "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    run = lambda *a: subprocess.run([sys.executable, str(ROOT / "src" / "seed.py"), *a], env=env, check=True, capture_output=True, text=True)
    assert "seeded" in run().stdout
    assert "already exists" in run().stdout
    (workspace / "sample-project" / "junk.txt").write_text("junk")
    assert "seeded" in run("--force").stdout
    assert not (workspace / "sample-project" / "junk.txt").exists()
    log = subprocess.run(["git", "log", "--oneline"], cwd=workspace / "sample-project", capture_output=True, text=True, check=True)
    assert len(log.stdout.splitlines()) == 1


def test_seed_apply_writes_item_files_and_commits(workspace: Path) -> None:
    import json

    env = {**os.environ, "WORKSPACE": str(workspace)}
    files = {"sample-project/calc.py": "def add(a, b):\n    return a + b\n", "sample-project/tests/test_extra.py": "def test_x():\n    assert True\n"}
    out = subprocess.run([sys.executable, str(ROOT / "src" / "seed.py"), "--force", "--apply", "-"], input=json.dumps(files), env=env, check=True, capture_output=True, text=True).stdout
    assert "applied 2 file(s)" in out
    assert (workspace / "sample-project" / "tests" / "test_extra.py").read_text().startswith("def test_x")
    log = subprocess.run(["git", "log", "--oneline"], cwd=workspace / "sample-project", check=True, capture_output=True, text=True).stdout
    assert "seed: item files (2)" in log and "seed: sample-project" in log
    bad = subprocess.run([sys.executable, str(ROOT / "src" / "seed.py"), "--force", "--apply", "-"], input=json.dumps({"../escape.txt": "x"}), env=env, capture_output=True, text=True)
    assert bad.returncode == 2 and "outside the workspace" in bad.stderr
