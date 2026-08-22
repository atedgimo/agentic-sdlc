"""PostgresRepository against a real Postgres (make orch-test-db starts a throwaway container)."""

import json
import os
from pathlib import Path

import pytest

from asdlc_orchestrator.models import Task, TaskSpec, TaskState
from asdlc_orchestrator.store import JsonFileRepository, PostgresRepository

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_PGHOST"), reason="set TEST_PGHOST (make orch-test-db)")


def _kwargs() -> dict:
    return dict(host=os.environ["TEST_PGHOST"], port=int(os.environ.get("TEST_PGPORT", "5432")),
                user=os.environ.get("TEST_PGUSER", "test"), password=os.environ.get("TEST_PGPASSWORD", "test"),
                database=os.environ.get("TEST_PGDATABASE", "test"))


async def _fresh(**kw) -> PostgresRepository:
    repo = PostgresRepository(connect_retries=3, connect_delay=0.5, **_kwargs(), **kw)
    await repo.init()
    async with repo._pool.acquire() as con:
        await con.execute("TRUNCATE tasks")
    return repo


async def test_roundtrip_list_order_and_upsert():
    repo = await _fresh()
    try:
        t1 = Task(spec=TaskSpec(goal="one")); t2 = Task(spec=TaskSpec(goal="two"))
        await repo.save(t1); await repo.save(t2)
        t1.state = TaskState.completed; t1.loops = 2
        await repo.save(t1)
        assert [t.spec.goal for t in await repo.list()] == ["two", "one"]
        got = await repo.get(t1.id)
        assert got.state is TaskState.completed and got.loops == 2 and got.created_at == t1.created_at
        assert await repo.get("missing") is None and await repo.count() == 2
    finally:
        await repo.close()


async def test_imports_json_snapshot_once(tmp_path: Path):
    snap = tmp_path / "tasks.json"
    json_repo = JsonFileRepository(snap)
    await json_repo.save(Task(spec=TaskSpec(goal="from-json")))
    repo = await _fresh()
    await repo.close()
    repo = PostgresRepository(import_from=snap, connect_retries=3, connect_delay=0.5, **_kwargs())
    await repo.init()
    try:
        assert [t.spec.goal for t in await repo.list()] == ["from-json"]
        await repo.save(Task(spec=TaskSpec(goal="new")))
        # a second init must not import again
        await repo.close(); await repo.init()
        assert await repo.count() == 2
    finally:
        await repo.close()


async def test_refuses_to_import_into_non_empty_table(tmp_path: Path):
    snap = tmp_path / "tasks.json"
    snap.write_text(json.dumps({"tasks": [Task(spec=TaskSpec(goal="stale")).model_dump(mode="json")]}))
    repo = await _fresh()
    await repo.save(Task(spec=TaskSpec(goal="live")))
    await repo.close()
    repo = PostgresRepository(import_from=snap, connect_retries=3, connect_delay=0.5, **_kwargs())
    await repo.init()
    try:
        assert [t.spec.goal for t in await repo.list()] == ["live"]
    finally:
        await repo.close()
