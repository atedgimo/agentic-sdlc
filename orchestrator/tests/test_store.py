from pathlib import Path

from asdlc_orchestrator.models import Task, TaskSpec, TaskState
from asdlc_orchestrator.store import JsonFileRepository


async def test_snapshot_roundtrip_and_ordering(tmp_path: Path):
    path = tmp_path / "state" / "tasks.json"  # parent dir does not exist yet
    repo = JsonFileRepository(path)
    t1 = Task(spec=TaskSpec(goal="one"))
    t2 = Task(spec=TaskSpec(goal="two"))
    await repo.save(t1)
    await repo.save(t2)
    t1.state = TaskState.completed
    await repo.save(t1)

    reloaded = JsonFileRepository(path)
    assert [t.spec.goal for t in await reloaded.list()] == ["two", "one"]  # newest first
    assert (await reloaded.get(t1.id)).state is TaskState.completed
    assert not [p for p in path.parent.iterdir() if p.name.startswith(".tasks-")]  # no temp files left behind


async def test_missing_file_is_empty(tmp_path: Path):
    repo = JsonFileRepository(tmp_path / "nope.json")
    assert await repo.list() == [] and await repo.get("x") is None and repo.kind == "json"


async def test_legacy_snapshot_without_step_loads_and_bad_records_are_skipped(tmp_path: Path, caplog):
    import json

    legacy = {"tasks": [
        {"id": "old1", "spec": {"goal": "g"}, "state": "completed", "created_at": "2026-08-22T10:00:00Z", "updated_at": "2026-08-22T10:00:00Z",
         "max_attempts": 1, "attempts": [{"n": 1, "agent": "coder", "started_at": "2026-08-22T10:00:00Z", "state": "completed"}]},
        {"id": "bad1", "spec": {}, "state": "completed"},
    ]}
    path = tmp_path / "tasks.json"; path.write_text(json.dumps(legacy))
    repo = JsonFileRepository(path)
    tasks = await repo.list()
    assert [t.id for t in tasks] == ["old1"] and tasks[0].attempts[0].step == "coder"
    assert "skipping unreadable task bad1" in caplog.text
