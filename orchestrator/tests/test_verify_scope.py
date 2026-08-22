"""Testing judges scope on the Coder's recorded writes, not on the directory tree (false 'unauthorized files')."""

from __future__ import annotations

from asdlc_orchestrator.a2a import history_to_events, summarize
from asdlc_orchestrator.models import Attempt, Task, TaskSpec
from asdlc_orchestrator.prompts import coder_changes, verify_text
from tests.conftest import make_pipeline
from tests.fakes import PLAN, coder_result


def test_summarize_records_writes_and_commits():
    s = summarize(history_to_events(coder_result(writes=["sample-project/calc.py", "sample-project/tests/test_power.py"])))
    assert s["writes"] == ["sample-project/calc.py", "sample-project/tests/test_power.py"]
    assert s["commits"] == ["abc1234"]


def _task(summaries: list[dict]) -> Task:
    task = Task(spec=TaskSpec(goal="g", project="sample-project"))
    task.cursor.pipeline, task.cursor.step_index, task.cursor.work_item = "feature", 4, 0
    task.artifacts.plan = PLAN
    for i, summary in enumerate(summaries, start=1):
        task.attempts.append(Attempt(n=i, step="implement", agent="coder", work_item=0, summary=summary))
    return task


def test_verify_text_lists_the_coders_writes_relative_to_the_project():
    step = make_pipeline().pipelines["feature"][4]
    task = _task([{"tools": ["write_file", "run_pytest"], "writes": ["sample-project/calc.py"], "commits": ["aaa111"]},
                  {"tools": ["write_file"], "writes": ["sample-project/tests/test_power.py"], "commits": []}])
    assert coder_changes(task, step) == (["calc.py", "tests/test_power.py"], ["aaa111"])
    text = verify_text(task, step)
    assert "files written: calc.py, tests/test_power.py; commits: aaa111" in text
    assert "never a scope violation" in text and "Never infer changes from list_files" in text


def test_verify_text_says_so_when_the_coder_changed_nothing():
    step = make_pipeline().pipelines["feature"][4]
    old_record = {"tools": ["git_commit", "list_files", "read_file", "run_pytest"]}  # persisted before writes were tracked
    assert coder_changes(_task([old_record]), step) == ([], [])
    assert "none — the Coder changed no file" in verify_text(_task([old_record]), step)
    unknown = {"tools": ["write_file", "run_pytest"]}  # old record that did write, paths unknown
    assert coder_changes(_task([unknown]), step)[0] is None
    assert "not recorded for this attempt" in verify_text(_task([unknown]), step)
