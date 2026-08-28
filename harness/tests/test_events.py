"""Step 15: the bash-only arm's event synthesis, checked against the orchestrator's OWN readers.

The contract is not "the JSON looks right" — it is that `a2a.history_to_events`, `a2a.summarize` and `gates` read a
synthesized task exactly as they read a real kagent one. Every test below round-trips through those functions.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from asdlc_orchestrator import gates
from asdlc_orchestrator.a2a import history_to_events, summarize

from events import build_task, changed_files, commits_since, looks_like_pytest, parse_pytest, synthesize

PASS_OUT = "collected 5 items\n\ntests/test_calc.py .....                     [100%]\n\n===== 5 passed in 0.01s ====="
FAIL_OUT = "collected 5 items\n\ntests/test_calc.py ..F..                      [100%]\n\n===== 2 failed, 3 passed in 0.04s ====="


def git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(cwd),
                        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, str]:
    """A clone-like repo with one base commit, as the orchestrator hands it to an attempt."""
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text("import calc\n\n\ndef test_add():\n    assert calc.add(1, 2) == 3\n")
    git(["init", "-q", "-b", "main"], tmp_path)
    git(["add", "-A"], tmp_path)
    git(["commit", "-q", "-m", "base"], tmp_path)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    return tmp_path, base


# ---- the pytest parser -------------------------------------------------------------------------
@pytest.mark.parametrize("out, passed, summary", [
    (PASS_OUT, True, "5 passed"),
    (FAIL_OUT, False, "2 failed, 3 passed"),
    ("===== no tests ran in 0.01s =====", False, "no tests ran"),          # collecting nothing is NOT a pass
    ("ERROR tests/test_x.py - ImportError\n==== 1 error in 0.2s ====", False, "1 error"),
    ("bash: pytest: command not found", False, "pytest output not recognised"),
])
def test_parse_pytest(out: str, passed: bool, summary: str) -> None:
    r = parse_pytest(out)
    assert r["passed"] is passed and r["summary"] == summary and r["exit_code"] == (0 if passed else 1)


def test_only_real_pytest_steps_become_run_pytest_events() -> None:
    assert looks_like_pytest("python -m pytest -q", PASS_OUT)
    assert looks_like_pytest("cd /workspace/tasks/x && pytest", FAIL_OUT)
    assert not looks_like_pytest("cat tests/test_calc.py", "def test_add(): ...")      # merely mentions tests
    assert not looks_like_pytest("echo 'pytest passed'", "pytest passed")              # claims it, never ran it


# ---- reading the workspace ---------------------------------------------------------------------
def test_changed_files_and_commits_cover_committed_and_uncommitted_work(repo) -> None:
    workdir, base = repo
    (workdir / "calc.py").write_text("def add(a, b):\n    return a + b\n\n\ndef power(a, b):\n    return a ** b\n")
    git(["add", "-A"], workdir)
    git(["commit", "-q", "-m", "feat: power"], workdir)
    (workdir / "notes.md").write_text("scratch\n")                       # untracked, never committed
    (workdir / "tests" / "test_calc.py").write_text("import calc\n")     # modified, uncommitted

    changed = {r["path"]: r for r in changed_files(str(workdir), base)}
    assert set(changed) == {"calc.py", "notes.md", "tests/test_calc.py"}
    assert changed["calc.py"]["lines_added"] == 4 and changed["calc.py"]["created"] is False
    assert changed["notes.md"]["created"] is True and changed["notes.md"]["lines_added"] == 1
    commits = commits_since(str(workdir), base)
    assert [c["message"] for c in commits] == ["feat: power"] and commits[0]["files"] == ["calc.py"]


# ---- the round trip that matters ----------------------------------------------------------------
def test_a_bash_run_reads_back_through_the_orchestrators_own_gate(repo) -> None:
    workdir, base = repo
    (workdir / "calc.py").write_text("def add(a, b):\n    return a + b\n\n\ndef power(a, b):\n    return a ** b\n")
    git(["add", "-A"], workdir)
    git(["commit", "-q", "-m", "add power"], workdir)
    task = synthesize(str(workdir), base, "tasks/ab12cd34",
                      [{"command": "sed -i s/x/y/ calc.py", "output": ""},
                       {"command": "python -m pytest -q", "output": FAIL_OUT},
                       {"command": "python -m pytest -q", "output": PASS_OUT}],
                      final_text="Added power and committed.", usage={"input": 900, "output": 120, "total": 1020})

    events = history_to_events(task)
    summary = summarize(events)
    assert summary["writes"] == ["tasks/ab12cd34/calc.py"]          # the clone prefix the gate normalises against
    assert summary["commits"] == [commits_since(str(workdir), base)[0]["commit"]]
    assert summary["usage"]["total"] == 1020
    assert summary["diffstat"]["tasks/ab12cd34/calc.py"] == [4, 0]

    # the LAST pytest decides, exactly as for a real Coder run
    assert gates.last_pytest(events)["response"]["passed"] is True
    assert gates.coder_evidence(events, "done").passed
    assert gates.coder_scope(events, "done", {"project": "tasks/ab12cd34", "files_allowed": ["calc.py"]}).passed


def test_out_of_scope_and_missing_pytest_still_fail_the_gate(repo) -> None:
    """The synthesis must not flatter the harness: a run that never tested, and a test-file edit, both still fail."""
    workdir, base = repo
    (workdir / "tests" / "test_calc.py").write_text("import calc\n\n\ndef test_add():\n    assert True\n")
    task = synthesize(str(workdir), base, "tasks/ab12cd34", [{"command": "ls", "output": "calc.py"}],
                      final_text="I looked around.")
    no_pytest = gates.coder_evidence(history_to_events(task), "done")
    assert not no_pytest.passed and "never ran the tests" in no_pytest.reasons[0]

    task2 = synthesize(str(workdir), base, "tasks/ab12cd34",
                       [{"command": "pytest -q", "output": PASS_OUT}], final_text="done")
    scoped = gates.coder_scope(history_to_events(task2), "done", {"project": "tasks/ab12cd34", "files_allowed": ["calc.py"]})
    assert not scoped.passed and "tests/test_calc.py" in scoped.reasons[0]


def test_build_artifacts_are_not_counted_as_writes(repo) -> None:
    """Running pytest leaves __pycache__/*.pyc. Arm A cannot report such a "write" (there is no tool call for it), so
    charging arm C for it would measure the reconstruction, not the harness. The gate itself is unchanged."""
    workdir, base = repo
    (workdir / "calc.py").write_text("def add(a, b):\n    return a + b\n\n\ndef power(a, b):\n    return a ** b\n")
    (workdir / "__pycache__").mkdir()
    (workdir / "__pycache__" / "calc.cpython-313.pyc").write_bytes(b"\x00compiled")
    (workdir / ".pytest_cache").mkdir()
    (workdir / ".pytest_cache" / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n")

    assert [r["path"] for r in changed_files(str(workdir), base)] == ["calc.py"]
    task = synthesize(str(workdir), base, "tasks/x", [{"command": "pytest -q", "output": PASS_OUT}], final_text="done")
    assert summarize(history_to_events(task))["writes"] == ["tasks/x/calc.py"]


def test_tool_speaking_harness_uses_the_same_builder() -> None:
    """Goose reports real tool calls (our MCP ToolServer) — same shape, no reconstruction."""
    task = build_task([("write_file", {"path": "tasks/x/calc.py", "content": "..."},
                        {"path": "tasks/x/calc.py", "created": False, "lines_added": 3, "lines_removed": 1}),
                       ("run_pytest", {"path": "tasks/x"}, {"passed": True, "summary": "5 passed", "output_tail": ""}),
                       ("git_commit", {"message": "fix", "path": "tasks/x"}, {"commit": "abc1234", "files": ["calc.py"]})],
                      "Done.", usage={"input": 10, "output": 2, "total": 12})
    events = history_to_events(task)
    assert summarize(events)["tools"] == ["git_commit", "run_pytest", "write_file"]
    assert gates.coder_evidence(events, "Done.").passed


def test_an_unreadable_workspace_raises_instead_of_reporting_an_empty_run(tmp_path) -> None:
    """The failure mode this guards against actually happened: git refused the clone ("dubious ownership"), the diff
    came back empty, and the gate passed on a run whose writes were invisible."""
    from events import GitUnavailable

    (tmp_path / "not-a-repo").mkdir()
    with pytest.raises(GitUnavailable):
        synthesize(str(tmp_path / "not-a-repo"), "HEAD", "tasks/x",
                   [{"command": "pytest -q", "output": PASS_OUT}], final_text="done")
