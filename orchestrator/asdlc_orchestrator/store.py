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

from datetime import datetime

from .memory import MAX_ACTIVE, ProjectNote
from .models import Event, Task

log = logging.getLogger(__name__)


class TaskRepository(Protocol):
    kind: str

    async def init(self) -> None: ...
    async def close(self) -> None: ...
    async def get(self, task_id: str) -> Task | None: ...
    async def list(self) -> list[Task]: ...
    async def save(self, task: Task) -> None: ...
    async def append_event(self, event: Event) -> Event: ...
    async def list_events(self, since: datetime | None = None, until: datetime | None = None, kinds: list[str] | None = None,
                          q: str | None = None, before: int | None = None, limit: int = 50, task_id: str | None = None) -> list[Event]: ...
    # step 11: project memory
    async def add_note(self, note: ProjectNote) -> ProjectNote: ...
    async def list_notes(self, project: str | None = None, active: bool = True, limit: int = 100) -> list[ProjectNote]: ...
    async def deactivate_note(self, note_id: int) -> bool: ...


def _event_matches(e: Event, since: datetime | None, until: datetime | None, kinds: list[str] | None, q: str | None,
                   before: int | None, task_id: str | None) -> bool:
    if since is not None and e.at < since:
        return False
    if until is not None and e.at > until:
        return False
    if kinds and e.kind not in kinds:
        return False
    if before is not None and (e.id is None or e.id >= before):
        return False
    if task_id and e.task_id != task_id:
        return False
    if q:
        hay = " ".join([e.text, e.actor, e.kind, e.task_id or ""]).lower()
        if q.lower() not in hay:
            return False
    return True


class MemoryRepository:
    kind = "memory"

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        self._events: list[Event] = []
        self._next_event_id = 1
        self._notes: list[ProjectNote] = []
        self._next_note_id = 1

    async def init(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, task_id: str) -> Task | None:
        t = self._tasks.get(task_id)
        return t.model_copy(deep=True) if t else None  # prod (Postgres) hands out fresh copies — tests must too

    async def list(self) -> list[Task]:
        return sorted((t.model_copy(deep=True) for t in self._tasks.values()), key=lambda t: t.created_at, reverse=True)

    async def save(self, task: Task) -> None:
        self._tasks[task.id] = task.model_copy(deep=True)

    async def append_event(self, event: Event) -> Event:
        event = event.model_copy(update={"id": self._next_event_id})
        self._next_event_id += 1
        self._events.append(event)
        return event

    async def list_events(self, since: datetime | None = None, until: datetime | None = None, kinds: list[str] | None = None,
                          q: str | None = None, before: int | None = None, limit: int = 50, task_id: str | None = None) -> list[Event]:
        rows = [e for e in self._events if _event_matches(e, since, until, kinds, q, before, task_id)]
        rows.sort(key=lambda e: (e.id or 0), reverse=True)
        return rows[:limit]

    async def add_note(self, note: ProjectNote) -> ProjectNote:
        """De-duplicated by text within the project; the oldest active notes beyond MAX_ACTIVE are retired."""
        for n in self._notes:
            if n.active and n.project == note.project and n.note == note.note:
                return n
        note = note.model_copy(update={"id": self._next_note_id})
        self._next_note_id += 1
        self._notes.append(note)
        active = [n for n in self._notes if n.active and n.project == note.project]
        for old in active[: max(0, len(active) - MAX_ACTIVE)]:
            old.active = False
        return note

    async def list_notes(self, project: str | None = None, active: bool = True, limit: int = 100) -> list[ProjectNote]:
        rows = [n for n in self._notes if (project is None or n.project == project) and (not active or n.active)]
        rows.sort(key=lambda n: (n.id or 0), reverse=True)
        return rows[:limit]

    async def deactivate_note(self, note_id: int) -> bool:
        for n in self._notes:
            if n.id == note_id and n.active:
                n.active = False
                return True
        return False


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

    async def append_event(self, event: Event) -> Event:
        event = await super().append_event(event)
        self._snapshot()
        return event

    async def add_note(self, note: ProjectNote) -> ProjectNote:
        note = await super().add_note(note)
        self._snapshot()
        return note

    async def deactivate_note(self, note_id: int) -> bool:
        ok = await super().deactivate_note(note_id)
        if ok:
            self._snapshot()
        return ok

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
        for raw in data.get("events", []):
            try:
                self._events.append(Event.model_validate(raw))
            except Exception as exc:
                log.warning("skipping unreadable event in %s: %s", self.path, str(exc)[:200])
        self._next_event_id = max((e.id or 0) for e in self._events) + 1 if self._events else 1
        for raw in data.get("notes", []):
            try:
                self._notes.append(ProjectNote.model_validate(raw))
            except Exception as exc:
                log.warning("skipping unreadable note in %s: %s", self.path, str(exc)[:200])
        self._next_note_id = max((n.id or 0) for n in self._notes) + 1 if self._notes else 1

    def _snapshot(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"tasks": [t.model_dump(mode="json") for t in sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)],
                   "events": [e.model_dump(mode="json") for e in self._events[-2000:]],
                   "notes": [n.model_dump(mode="json") for n in self._notes]}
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
    CREATE TABLE IF NOT EXISTS events (
        id          bigserial PRIMARY KEY,
        at          timestamptz NOT NULL,
        kind        text NOT NULL,
        task_id     text,
        actor       text NOT NULL,
        text        text NOT NULL,
        data        jsonb NOT NULL DEFAULT '{}'::jsonb,
        trace_url   text
    );
    CREATE INDEX IF NOT EXISTS events_at_idx ON events (at DESC);
    CREATE INDEX IF NOT EXISTS events_task_idx ON events (task_id);
    CREATE TABLE IF NOT EXISTS project_memory (
        id          bigserial PRIMARY KEY,
        project     text NOT NULL,
        kind        text NOT NULL,
        note        text NOT NULL,
        source_task text,
        source_step text,
        at          timestamptz NOT NULL,
        active      boolean NOT NULL DEFAULT true
    );
    CREATE INDEX IF NOT EXISTS project_memory_project_idx ON project_memory (project, active, id DESC);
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

    async def append_event(self, event: Event) -> Event:
        async with self._pool.acquire() as con:
            new_id = await con.fetchval(
                """INSERT INTO events (at, kind, task_id, actor, text, data, trace_url)
                   VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7) RETURNING id""",
                event.at, event.kind, event.task_id, event.actor, event.text, json.dumps(event.data), event.trace_url)
        return event.model_copy(update={"id": int(new_id)})

    async def list_events(self, since: datetime | None = None, until: datetime | None = None, kinds: list[str] | None = None,
                          q: str | None = None, before: int | None = None, limit: int = 50, task_id: str | None = None) -> list[Event]:
        where: list[str] = []
        args: list[Any] = []

        def arg(v: Any) -> str:
            args.append(v)
            return f"${len(args)}"

        if since is not None:
            where.append(f"at >= {arg(since)}")
        if until is not None:
            where.append(f"at <= {arg(until)}")
        if kinds:
            where.append(f"kind = ANY({arg(kinds)}::text[])")
        if before is not None:
            where.append(f"id < {arg(before)}")
        if task_id:
            where.append(f"task_id = {arg(task_id)}")
        if q:
            where.append(f"(text ILIKE {arg('%' + q + '%')} OR actor ILIKE {arg('%' + q + '%')} OR kind ILIKE {arg('%' + q + '%')} OR task_id ILIKE {arg('%' + q + '%')})")
        sql = "SELECT id, at, kind, task_id, actor, text, data, trace_url FROM events"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY id DESC LIMIT {arg(limit)}"
        async with self._pool.acquire() as con:
            rows = await con.fetch(sql, *args)
        return [Event(id=r["id"], at=r["at"], kind=r["kind"], task_id=r["task_id"], actor=r["actor"], text=r["text"],
                      data=json.loads(r["data"]) if isinstance(r["data"], str) else dict(r["data"] or {}), trace_url=r["trace_url"]) for r in rows]

    # ---- step 11: project memory ---------------------------------------------------------------
    @staticmethod
    def _note(r: Any) -> ProjectNote:
        return ProjectNote(id=r["id"], project=r["project"], kind=r["kind"], note=r["note"], source_task=r["source_task"],
                           source_step=r["source_step"], at=r["at"], active=r["active"])

    async def add_note(self, note: ProjectNote) -> ProjectNote:
        async with self._pool.acquire() as con:
            row = await con.fetchrow("SELECT * FROM project_memory WHERE project = $1 AND note = $2 AND active ORDER BY id DESC LIMIT 1",
                                     note.project, note.note)
            if row:
                return self._note(row)
            row = await con.fetchrow(
                """INSERT INTO project_memory (project, kind, note, source_task, source_step, at, active)
                   VALUES ($1, $2, $3, $4, $5, $6, true) RETURNING *""",
                note.project, note.kind, note.note, note.source_task, note.source_step, note.at)
            await con.execute(
                """UPDATE project_memory SET active = false WHERE project = $1 AND active AND id NOT IN
                   (SELECT id FROM project_memory WHERE project = $1 AND active ORDER BY id DESC LIMIT $2)""",
                note.project, MAX_ACTIVE)
        return self._note(row)

    async def list_notes(self, project: str | None = None, active: bool = True, limit: int = 100) -> list[ProjectNote]:
        where, args = [], []
        if project is not None:
            args.append(project)
            where.append(f"project = ${len(args)}")
        if active:
            where.append("active")
        args.append(limit)
        sql = "SELECT * FROM project_memory" + (" WHERE " + " AND ".join(where) if where else "") + f" ORDER BY id DESC LIMIT ${len(args)}"
        async with self._pool.acquire() as con:
            rows = await con.fetch(sql, *args)
        return [self._note(r) for r in rows]

    async def deactivate_note(self, note_id: int) -> bool:
        async with self._pool.acquire() as con:
            out = await con.execute("UPDATE project_memory SET active = false WHERE id = $1 AND active", note_id)
        return out.endswith("1")
