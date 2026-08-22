"""Synthetic A2A results (kagent shape) and fake A2A clients shared by the tests."""

from __future__ import annotations

import json
import uuid
from typing import Any


from asdlc_orchestrator.canned import (  # noqa: F401,E402  (re-exported for the tests)
    ADR, PLAN, SPEC, _call, _msg, _resp, artifact_result, build_result, coder_result, confirmation_part, paused_result,
    rejected_result, split_at_tool, testing_result,
)


# ---- routing fake client: agent name (from the URL) → queue of results / exceptions ----
class FakeRouter:
    def __init__(self, **queues: list[Any]) -> None:
        self.queues: dict[str, list[Any]] = {k: list(v) for k, v in queues.items()}
        self.calls: list[tuple[str, str]] = []  # (agent, text)

    def client(self, url: str) -> "FakeClient":
        agent = url.rstrip("/").rsplit("/", 1)[-1]
        return FakeClient(self, agent)


class FakeClient:
    def __init__(self, router: FakeRouter, agent: str) -> None:
        self.router, self.agent = router, agent

    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]:
        self.router.calls.append((self.agent, text))
        queue = self.router.queues.get(self.agent)
        if not queue:
            raise RuntimeError(f"no canned result for agent {self.agent!r}")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeA2A:
    def __init__(self, result: dict[str, Any] | None = None, error: Exception | None = None):
        self.result, self.error, self.calls = result, error, []

    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]:
        self.calls.append(text)
        if self.error:
            raise self.error
        assert self.result is not None
        return self.result
