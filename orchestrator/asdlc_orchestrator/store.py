"""Task repositories (async).

`TaskRepository` is the seam between the engine and persistence:
  * JsonFileRepository — in-memory + atomic JSON snapshot (local runs, tests, and the
    one-time import source when moving to Postgres)
  * PostgresRepository — each Task stored as one JSONB document (id/state/timestamps
    as columns for listing); asyncpg reads PGHOST/PGPORT/PGDATABASE/PGUSER/PGPASSWORD.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Protocol

from .models import Task

log = logging.getLogger(__name__)


class TaskRepository(Protocol):
    kind: str

    async def init(self) -> None: ...
    async def close(self) -> None: ...
    async def get(self, task_id: str) -> Task | None: ...
    async def list(self) -> list[Task]: ...
    async def save(self, task: Task) -> None: ...


class MemoryRepository:
    kind = "memory"

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}

    async def init(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    async def list(self) -> list[Task]:
        return sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)

    async def save(self, task: Task) -> None:
        self._tasks[task.id] = task


class JsonFileRepository(MemoryRepository):
    """MemoryRepository + snapshot of every change to a JSON file (write temp → rename)."""

    kind = "json"

    def __init__(self, path: str | os.PathLike[str]) -> None:
        super().__init__()
        self.path = Path(path)
        self._load()

    async def save(self, task: Task) -> None:
        await super().save(task)
        self._snapshot()

    def _load(self) -> None:
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text() or "{}")
        for raw in data.get("tasks", []):
            try:
                t = Task.model_validate(raw)
            except Exception as exc:  # one bad record must not take the service down
                log.warning("skipping unreadable task %s in %s: %s", (raw or {}).get("id"), self.path, str(exc)[:200])
                continue
            self._tasks[t.id] = t

    def _snapshot(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"tasks": [t.model_dump(mode="json") for t in sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)]}
        fd, tmp = tempfile.mkstemp(prefix=".tasks-", suffix=".json", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(payload, f, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            try:
                os.unlink(tmp)
            finally:
                raise


class PostgresRepository:
    """Tasks as JSONB documents. Connection settings come from PG* env unless given as kwargs."""

    kind = "postgres"
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS tasks (
        id          text PRIMARY KEY,
        state       text NOT NULL,
        created_at  timestamptz NOT NULL,
        updated_at  timestamptz NOT NULL,
        doc         jsonb NOT NULL
    );
    CREATE INDEX IF NOT EXISTS tasks_created_at_idx ON tasks (created_at DESC);
    """

    def __init__(self, import_from: str | os.PathLike[str] | None = None, connect_retries: int = 20,
                 connect_delay: float = 3.0, **connect_kwargs: Any) -> None:
        self.import_from = Path(import_from) if import_from else None
        self.connect_retries = connect_retries
        self.connect_delay = connect_delay
        self.connect_kwargs = connect_kwargs
        self._pool: Any = None

    async def init(self) -> None:
        import asyncpg

        last: Exception | None = None
        for i in range(self.connect_retries):
            try:
                self._pool = await asyncpg.create_pool(min_size=1, max_size=5, **self.connect_kwargs)
                break
            except (OSError, asyncpg.PostgresError, ConnectionError) as exc:
                last = exc
                log.warning("postgres not ready (%s) — retry %d/%d in %.0fs", exc, i + 1, self.connect_retries, self.connect_delay)
                await asyncio.sleep(self.connect_delay)
        if self._pool is None:
            raise RuntimeError(f"could not connect to postgres: {last}")
        async with self._pool.acquire() as con:
            await con.execute(self.SCHEMA)
        await self._import_snapshot()

    async def _import_snapshot(self) -> None:
        """One-time migration: if the table is empty and a JSON snapshot exists, import it."""
        if not self.import_from or not self.import_from.exists():
            return
        async with self._pool.acquire() as con:
            if await con.fetchval("SELECT count(*) FROM tasks"):
                return
        imported = JsonFileRepository(self.import_from)
        tasks = await imported.list()
        for t in tasks:
            await self.save(t)
        if tasks:
            log.info("imported %d task(s) from %s into postgres", len(tasks), self.import_from)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def get(self, task_id: str) -> Task | None:
        async with self._pool.acquire() as con:
            row = await con.fetchrow("SELECT doc FROM tasks WHERE id = $1", task_id)
        return Task.model_validate_json(row["doc"]) if row else None

    async def list(self) -> list[Task]:
        async with self._pool.acquire() as con:
            rows = await con.fetch("SELECT doc FROM tasks ORDER BY created_at DESC")
        out: list[Task] = []
        for r in rows:
            try:
                out.append(Task.model_validate_json(r["doc"]))
            except Exception as exc:
                log.warning("skipping unreadable task document: %s", str(exc)[:200])
        return out

    async def save(self, task: Task) -> None:
        doc = task.model_dump_json()
        async with self._pool.acquire() as con:
            await con.execute(
                """INSERT INTO tasks (id, state, created_at, updated_at, doc)
                   VALUES ($1, $2, $3, $4, $5::jsonb)
                   ON CONFLICT (id) DO UPDATE SET state = EXCLUDED.state, updated_at = EXCLUDED.updated_at, doc = EXCLUDED.doc""",
                task.id, str(task.state), task.created_at, task.updated_at, doc,
            )

    async def count(self) -> int:
        async with self._pool.acquire() as con:
            return int(await con.fetchval("SELECT count(*) FROM tasks"))
