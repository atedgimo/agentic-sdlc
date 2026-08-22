from pathlib import Path

from asdlc_orchestrator.models import Task, TaskSpec, TaskState
from asdlc_orchestrator.store import JsonFileRepository


def test_snapshot_roundtrip_and_ordering(tmp_path: Path):
    path = tmp_path / "state" / "tasks.json"  # parent dir does not exist yet
    repo = JsonFileRepository(path)
    first = repo.get  # noqa: F841  (protocol surface)
    t1 = Task(spec=TaskSpec(goal="one"))
    t2 = Task(spec=TaskSpec(goal="two"))
    repo.save(t1)
    repo.save(t2)
    t1.state = TaskState.completed
    repo.save(t1)

    reloaded = JsonFileRepository(path)
    assert [t.spec.goal for t in reloaded.list()] == ["two", "one"]  # newest first
    assert reloaded.get(t1.id).state is TaskState.completed
    assert not [p for p in path.parent.iterdir() if p.name.startswith(".tasks-")]  # no temp files left behind


def test_missing_file_is_empty(tmp_path: Path):
    repo = JsonFileRepository(tmp_path / "nope.json")
    assert repo.list() == [] and repo.get("x") is None
