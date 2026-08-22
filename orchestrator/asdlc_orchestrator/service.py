"""The orchestration logic: a small, deterministic state machine per task.

    queued ──run_task()──► running ──► completed   (A2A task state == "completed")
                                   └─► failed      (agent failed/canceled, transport error, unknown agent)

One attempt per task in step 4 (`Task.max_attempts = 1`); step 5 turns this into
the Coder↔Testing loop with escalation. Every transition is saved through the
repository; every attempt is one Langfuse trace.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Protocol

from . import tracing
from .a2a import A2AClient, final_text, history_to_events, summarize
from .models import Attempt, Task, TaskSpec, TaskState, utcnow
from .registry import Pipeline
from .store import TaskRepository

log = logging.getLogger(__name__)


class AgentClient(Protocol):
    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]: ...


ClientFactory = Callable[[str], AgentClient]


def compose_task_text(spec: TaskSpec) -> str:
    """The message the agent receives. Deterministic; the 'narrow scope' lives here + in the agent prompt."""
    return f"Project directory: {spec.project}\nTask: {spec.goal}"


class Orchestrator:
    def __init__(
        self,
        repo: TaskRepository,
        pipeline: Pipeline,
        client_factory: ClientFactory | None = None,
        model: str = "gemini-3.5-flash-lite",
    ) -> None:
        self.repo = repo
        self.pipeline = pipeline
        self.client_factory: ClientFactory = client_factory or (lambda url: A2AClient(url))
        self.model = model

    # ---- commands -------------------------------------------------------------
    def create(self, spec: TaskSpec) -> Task:
        task = Task(spec=spec)
        self.repo.save(task)
        return task

    async def run_task(self, task_id: str) -> Task:
        task = self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        if task.state is not TaskState.queued:
            return task

        agent = self.pipeline.agent(task.spec.agent)
        task.state = TaskState.running
        attempt = Attempt(n=len(task.attempts) + 1, agent=task.spec.agent)
        task.attempts.append(attempt)
        task.touch()
        self.repo.save(task)

        text = compose_task_text(task.spec)
        t0 = time.time()
        with tracing.task_trace(
            "orchestrate-task",
            tags=["orchestrator", "step-4", task.spec.agent],
            metadata={"task_id": task.id, "agent": task.spec.agent, "project": task.spec.project},
        ) as root:
            if agent is None:
                attempt.state = TaskState.failed
                attempt.error = f"unknown agent {task.spec.agent!r} (not in the declared pipeline)"
            else:
                try:
                    with tracing.agent_observation(agent.name) as obs:
                        result = await self.client_factory(agent.a2a_url).send_task(text)
                        events = history_to_events(result)
                        attempt.summary = summarize(events) | {"seconds": round(time.time() - t0, 2)}
                        attempt.report = final_text(result)
                        attempt.a2a_task_id = result.get("id")
                        attempt.a2a_state = (result.get("status") or {}).get("state")
                        tracing.record_events(events, self.model)
                        if obs is not None:
                            obs.update(input=text, output=attempt.report, metadata=attempt.summary)
                    if attempt.a2a_state == "completed":
                        attempt.state = TaskState.completed
                    else:
                        attempt.state = TaskState.failed
                        attempt.error = f"agent ended in state {attempt.a2a_state!r}: {attempt.report[:300] if attempt.report else ''}"
                except Exception as exc:  # transport / protocol errors → failed attempt, service keeps running
                    log.exception("task %s attempt %d failed", task.id, attempt.n)
                    attempt.state = TaskState.failed
                    attempt.error = f"{type(exc).__name__}: {exc}"
            attempt.trace_id = tracing.current_trace_id()
            attempt.trace_url = tracing.trace_url(attempt.trace_id)
            if root is not None:
                root.update(input=text, output=attempt.report or attempt.error,
                            metadata={"state": attempt.state, **attempt.summary})

        attempt.finished_at = utcnow()
        task.state = attempt.state
        task.touch()
        self.repo.save(task)
        tracing.flush()
        log.info("task %s → %s (%s)", task.id, task.state, attempt.error or attempt.summary)
        return task
