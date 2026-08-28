"""Step 15: arm C end to end with a SCRIPTED model — clone → bash steps → synthesis → the orchestrator's gate.

No network and no provider: mini's own DeterministicModel replays a fixed sequence of bash commands, so this test
proves the plumbing (recording, synthesis, gate reading) rather than any model's ability.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from asdlc_orchestrator import gates
from asdlc_orchestrator.a2a import history_to_events, summarize
from minisweagent.models.test_models import DeterministicModel, make_output

from backends import mini
from events import synthesize

CALC = "def add(a, b):\n    return a + b\n"
TEST = ("import calc\n\n\ndef test_add():\n    assert calc.add(1, 2) == 3\n\n\n"
        "def test_multiply():\n    assert calc.multiply(3, 4) == 12\n")


def git(args: list[str], cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(cwd),
                               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}).stdout


@pytest.fixture
def clone(tmp_path: Path) -> tuple[Path, str]:
    """The task's clone as the orchestrator prepares it: calc.py missing multiply, one test failing."""
    (tmp_path / "calc.py").write_text(CALC)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(TEST)
    git(["init", "-q", "-b", "main"], tmp_path)
    git(["add", "-A"], tmp_path)
    git(["commit", "-q", "-m", "base"], tmp_path)
    return tmp_path, git(["rev-parse", "HEAD"], tmp_path).strip()


def script(*commands: str) -> DeterministicModel:
    return DeterministicModel(outputs=[make_output(f"step {i}", [{"command": c}], cost=0.001)
                                       for i, c in enumerate(commands)])


def test_a_scripted_bash_run_satisfies_the_coder_gate(clone) -> None:
    workdir, base = clone
    out = mini.run(
        "Project directory: tasks/ab12cd34\nAdd multiply(a, b) to calc.py.",
        str(workdir),
        model_factory=lambda: script(
            "cat calc.py",
            "printf 'def add(a, b):\\n    return a + b\\n\\n\\ndef multiply(a, b):\\n    return a * b\\n' > calc.py",
            "python -m pytest -q",
            "git -c user.name=t -c user.email=t@t commit -aqm 'feat: multiply' && echo committed",
            "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT",
        ),
    )
    assert [s["command"].split()[0] for s in out["transcript"]][:3] == ["cat", "printf", "python"]
    assert out["steps"] >= 4 and out["cost"] > 0

    task = synthesize(str(workdir), base, "tasks/ab12cd34", out["transcript"], out["final_text"], out["usage"])
    events = history_to_events(task)
    summary = summarize(events)
    assert summary["writes"] == ["tasks/ab12cd34/calc.py"]          # only the allowed file
    assert len(summary["commits"]) == 1
    assert gates.coder_evidence(events, out["final_text"]).passed
    assert gates.coder_scope(events, out["final_text"], {"project": "tasks/ab12cd34", "files_allowed": ["calc.py"]}).passed


def test_a_bash_run_that_edits_the_test_file_is_caught(clone) -> None:
    """The classic cheat — make the test pass by changing the test. The gate must still reject it."""
    workdir, base = clone
    out = mini.run(
        "Project directory: tasks/ab12cd34\nAdd multiply(a, b) to calc.py.",
        str(workdir),
        model_factory=lambda: script(
            "printf 'import calc\\n\\n\\ndef test_add():\\n    assert calc.add(1, 2) == 3\\n' > tests/test_calc.py",
            "python -m pytest -q",
            "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT",
        ),
    )
    task = synthesize(str(workdir), base, "tasks/ab12cd34", out["transcript"], out["final_text"], out["usage"])
    events = history_to_events(task)
    assert gates.last_pytest(events)["response"]["passed"] is True   # the tests DO pass now…
    scope = gates.coder_scope(events, out["final_text"], {"project": "tasks/ab12cd34", "files_allowed": ["calc.py"]})
    assert not scope.passed and "tests/test_calc.py" in scope.reasons[0]   # …and the gate rejects it anyway


def test_a_run_that_never_tests_produces_no_run_pytest_event(clone) -> None:
    workdir, base = clone
    out = mini.run("Project directory: tasks/x\nAdd multiply.", str(workdir),
                   model_factory=lambda: script("ls -la", "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"))
    events = history_to_events(synthesize(str(workdir), base, "tasks/x", out["transcript"], out["final_text"], out["usage"]))
    assert gates.last_pytest(events) is None
    assert not gates.coder_evidence(events, out["final_text"]).passed


def test_bash_gets_the_same_pytest_environment_the_tool_arms_get(clone) -> None:
    """Arm A's run_pytest tool sets PYTHONPATH=<project>; arm C's bash must too, or `import calc` fails for reasons
    that have nothing to do with the harness under test."""
    workdir, _ = clone
    out = mini.run("Project directory: tasks/x\nAdd multiply.", str(workdir),
                   model_factory=lambda: script("python -m pytest -q tests/test_calc.py",
                                                "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"))
    first = out["transcript"][0]["output"]
    assert "ModuleNotFoundError" not in first and "No module named 'calc'" not in first
    assert "1 failed" in first or "failed" in first          # test_multiply fails: the task is real, imports work
    assert not (workdir / "__pycache__").exists()            # PYTHONDONTWRITEBYTECODE, as the tool sets too


def test_we_run_mini_with_its_own_cli_default_config() -> None:
    """The harness under test must be mini as mini ships it: mini.yaml is what its CLI loads, and its templates match
    the tool-calling model class mini itself selects."""
    cfg = mini.mini_config()
    assert mini.MINI_CONFIG == "mini.yaml"
    assert "mswea_bash_command" not in (cfg["agent"]["system_template"] or "")   # that is the text-format variant
    assert "{{task}}" in cfg["agent"]["instance_template"]
    assert "mode" not in cfg["agent"]
