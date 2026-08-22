"""Task repositories.

`TaskRepository` is the seam for step 5 (Postgres). Step 4 ships an in-memory
repository with an atomic JSON snapshot so a pod restart does not lose tasks.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Protocol

from .models import Task


class TaskRepository(Protocol):
    def get(self, task_id: str) -> Task | None: ...
    def list(self) -> list[Task]: ...
    def save(self, task: Task) -> None: ...


class MemoryRepository:
    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}

    def get(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def list(self) -> list[Task]:
        return sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)

    def save(self, task: Task) -> None:
        self._tasks[task.id] = task


class JsonFileRepository(MemoryRepository):
    """MemoryRepository + snapshot of every change to a JSON file (write temp → rename)."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        super().__init__()
        self.path = Path(path)
        self._load()

    def save(self, task: Task) -> None:
        super().save(task)
        self._snapshot()

    def _load(self) -> None:
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text() or "{}")
        for raw in data.get("tasks", []):
            t = Task.model_validate(raw)
            self._tasks[t.id] = t

    def _snapshot(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"tasks": [t.model_dump(mode="json") for t in self.list()]}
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
