"""The orchestration engine — a pausable, resumable state machine over the declared pipelines.

    advance(task)  = run ONE attempt for the step under the cursor, persist, then either
                     stop (awaiting_approval / escalated / failed / completed) or move the cursor.
    run_task(task) = advance until the task is no longer `running` (what the API schedules).
    decide(task)   = a human's approve / changes / cancel / retry.

    queued ─► [step] ─gate─► (approval? awaiting_approval ─approve─►) next step … ─► completed
                 ▲ gate failed: on_fail + loops < max_loops (feedback) │ loops exhausted → escalated ─retry/cancel─►
    per_work_item steps run once per plan.tasks[i], in order, each with its own loop budget.
    transport / protocol errors (after rate-limit retries) ─► failed

Every transition is persisted; each task is one Langfuse trace (attempts attach to the root).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, Protocol

from . import gates, prompts, tracing
from .a2a import A2AClient, final_text, history_to_events, summarize
from .models import Attempt, Decision, GateResult, Pending, Task, TaskSpec, TaskState, utcnow
from .registry import Pipeline, PipelineStep
from .store import TaskRepository

log = logging.getLogger(__name__)

RATE_LIMIT_MARKERS = ("429", "RESOURCE_EXHAUSTED", "rate limit", "Rate limit")
ACTIVE = (TaskState.queued, TaskState.running)


class AgentClient(Protocol):
    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]: ...


ClientFactory = Callable[[str], AgentClient]
Sleeper = Callable[[float], Awaitable[None]]


def is_rate_limited(text: str | None) -> bool:
    return bool(text) and any(m in text for m in RATE_LIMIT_MARKERS)


class Orchestrator:
    def __init__(
        self,
        repo: TaskRepository,
        pipeline: Pipeline,
        client_factory: ClientFactory | None = None,
        model: str = "gemini-3.5-flash-lite",
        retry_attempts: int = 3,
        retry_backoff: float = 30.0,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        self.repo = repo
        self.pipeline = pipeline
        self.client_factory: ClientFactory = client_factory or (lambda url: A2AClient(url))
        self.model = model
        self.retry_attempts = retry_attempts
        self.retry_backoff = retry_backoff
        self._sleep = sleep

    # ---- commands -------------------------------------------------------------
    async def create(self, spec: TaskSpec) -> Task:
        name = "adhoc" if spec.agent else (spec.pipeline or "code")
        if name != "adhoc":
            self.pipeline.steps_for(name)  # KeyError for unknown pipelines → 422 in the API
        task = Task(spec=spec)
        task.cursor.pipeline = name
        task.max_loops = spec.max_loops if spec.max_loops is not None else (self.pipeline.max_loops(name) if name != "adhoc" else 0)
        await self.repo.save(task)
        return task

    async def run_task(self, task_id: str) -> Task:
        """Advance until the task stops (approval, end, failure, escalation)."""
        task = await self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        while task.state in ACTIVE:
            task = await self.advance(task_id)
        return task

    async def decide(self, task_id: str, decision: str, comment: str | None = None) -> Task:
        task = await self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        step_name = task.pending.step if task.pending else (task.escalation or {}).get("step", "")
        attempt_n = task.pending.attempt_n if task.pending else (task.last_attempt.n if task.last_attempt else None)
        rec = Decision(step=step_name, attempt_n=attempt_n, decision=decision, comment=comment)  # type: ignore[arg-type]
        if decision == "approve":
            if task.state is not TaskState.awaiting_approval:
                raise ValueError(f"approve: task is {task.state}, not awaiting_approval")
            task.pending = None
            self._move_forward(task)
            if task.state is not TaskState.completed:
                task.state = TaskState.running
        elif decision == "changes":
            if task.state is not TaskState.awaiting_approval:
                raise ValueError(f"changes: task is {task.state}, not awaiting_approval")
            if not comment:
                raise ValueError("changes: a comment describing the requested changes is required")
            task.pending = None
            task.feedback = f"Requested by the human reviewer: {comment}"
            task.state = TaskState.running  # same step re-runs; does not count against max_loops
        elif decision == "retry":
            if task.state is not TaskState.escalated:
                raise ValueError(f"retry: task is {task.state}, not escalated")
            task.loops = 0
            task.escalation = None
            task.feedback = f"Requested by the human reviewer: {comment}" if comment else task.feedback
            task.state = TaskState.running
        elif decision == "cancel":
            if task.state in (TaskState.completed, TaskState.cancelled):
                raise ValueError(f"cancel: task is already {task.state}")
            task.pending = None
            task.state = TaskState.cancelled
        else:
            raise ValueError(f"unknown decision {decision!r}")
        task.decisions.append(rec)
        await self._save(task)
        return task

    async def recover(self) -> list[str]:
        """After a restart: tasks left `running` get their open attempt failed and are re-scheduled at the cursor."""
        ids: list[str] = []
        for task in await self.repo.list():
            if task.state is TaskState.running:
                last = task.last_attempt
                if last is not None and last.finished_at is None:
                    last.state = TaskState.failed
                    last.error = "interrupted by an orchestrator restart"
                    last.finished_at = utcnow()
                await self._save(task)
                ids.append(task.id)
        return ids

    # ---- the engine -------------------------------------------------------------
    def _steps(self, task: Task) -> list[PipelineStep]:
        if task.cursor.pipeline == "adhoc":
            return [PipelineStep(step=task.spec.agent or "adhoc", agent=task.spec.agent or "")]
        return self.pipeline.steps_for(task.cursor.pipeline)

    async def advance(self, task_id: str) -> Task:
        task = await self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        if task.state not in ACTIVE:
            return task
        steps = self._steps(task)
        task.state = TaskState.running
        if task.cursor.step_index >= len(steps):  # resumed after the final approval
            task.state = TaskState.completed
            await self._save(task)
            return task
        step = steps[task.cursor.step_index]
        if step.per_work_item and task.cursor.work_item is None:
            if not (task.artifacts.plan or {}).get("tasks"):
                task.state = TaskState.failed
                task.attempts.append(Attempt(n=len(task.attempts) + 1, step=step.step, agent=step.agent, state=TaskState.failed,
                                             finished_at=utcnow(), error="no plan with tasks — cannot run per-work-item steps"))
                await self._save(task)
                return task
            task.cursor.work_item = 0
        agent = self.pipeline.agent(step.agent)
        if agent is None:
            task.state = TaskState.failed
            task.attempts.append(Attempt(n=len(task.attempts) + 1, step=step.step, agent=step.agent, state=TaskState.failed,
                                         finished_at=utcnow(), error=f"unknown agent {step.agent!r} (not in the declared pipeline)"))
            await self._save(task)
            return task
        hard_cap = 2 * task.max_loops + 3 * len(steps) * max(1, len((task.artifacts.plan or {}).get("tasks") or [1])) + 3
        if len(task.attempts) >= hard_cap:
            task.state = TaskState.failed
            if task.last_attempt:
                task.last_attempt.error = (task.last_attempt.error or "") + f" | attempt cap {hard_cap} reached"
            await self._save(task)
            return task

        feedback, task.feedback = task.feedback, None
        text = prompts.text_for(step, task, feedback)
        attempt = Attempt(n=len(task.attempts) + 1, step=step.step, agent=step.agent, work_item=task.cursor.work_item, input_context=feedback)
        task.attempts.append(attempt)
        await self._save(task)

        ctx = self._gate_ctx(task, step)
        with tracing.task_trace("orchestrate-task", tags=["orchestrator", "step-6", task.cursor.pipeline, step.agent],
                                metadata={"task_id": task.id, "project": task.spec.project, "step": step.step, "attempt": attempt.n},
                                trace_id=task.trace_id, parent_span_id=task.trace_span_id) as root:
            if root is not None and task.trace_id is None:
                task.trace_id, task.trace_span_id = getattr(root, "trace_id", None), getattr(root, "id", None)
            gate = await self._run_attempt(attempt, step, agent.a2a_url, text, ctx)
            if root is not None:
                root.update(input=text[:2000], output=attempt.report or attempt.error,
                            metadata={"step": step.step, "attempt": attempt.n, "gate": gate.model_dump() if gate else None})
        attempt.finished_at = utcnow()

        if gate is None:  # transport/protocol failure
            task.state = TaskState.failed
        elif gate.passed:
            if step.artifact_kind and gate.artifact is not None:
                attempt.artifact = gate.artifact
                task.artifacts.set(step.artifact_kind, gate.artifact)
            if step.approval and not task.spec.auto_approve:
                task.state = TaskState.awaiting_approval
                task.pending = Pending(step=step.step, attempt_n=attempt.n, artifact_kind=step.artifact_kind)
            else:
                self._move_forward(task)
        else:  # gate failed → loop back or escalate (the step's own budget, unless the task overrides it)
            limit = task.spec.max_loops if task.spec.max_loops is not None else step.max_loops
            if step.on_fail is not None and task.loops < limit:
                task.loops += 1
                task.feedback = gate.feedback or "; ".join(gate.reasons)
                if task.cursor.pipeline != "adhoc":
                    task.cursor.step_index = self.pipeline.step_index(task.cursor.pipeline, step.on_fail)
                log.info("task %s: gate %s failed at %s → loop %d/%d back to %s", task.id, gate.name, step.step,
                         task.loops, task.max_loops, step.on_fail)
            elif step.on_fail is not None:
                task.state = TaskState.escalated
                task.escalation = {"reason": f"{gate.name} failed {task.loops + 1} times (max_loops={limit})",
                                   "step": step.step, "attempts": len(task.attempts),
                                   "feedback": gate.feedback or "; ".join(gate.reasons)}
                task.feedback = gate.feedback or "; ".join(gate.reasons)
            else:
                task.state = TaskState.failed
                attempt.error = f"gate {gate.name} failed: " + "; ".join(gate.reasons)
        await self._save(task)
        if task.state not in ACTIVE:
            tracing.flush()
        log.info("task %s: attempt %d %s/%s → %s (task %s, cursor %s)", task.id, attempt.n, step.step, step.agent,
                 attempt.state, task.state, task.cursor.model_dump())
        return task

    def _gate_ctx(self, task: Task, step: PipelineStep) -> dict[str, Any]:
        item = task.work_item() or {}
        return {"project": task.spec.project, "artifact_path": step.artifact_path, "files_allowed": item.get("files_allowed") or []}

    def _move_forward(self, task: Task) -> None:
        """Advance the cursor after a passed (and approved) step; handles the per-work-item block."""
        steps = self._steps(task)
        idx = task.cursor.step_index
        step = steps[idx]
        task.feedback = None
        nxt = idx + 1
        if step.per_work_item:
            if nxt < len(steps) and steps[nxt].per_work_item:
                task.cursor.step_index = nxt
                return
            n_items = len((task.artifacts.plan or {}).get("tasks") or [])
            if task.cursor.work_item is not None and task.cursor.work_item + 1 < n_items:
                task.cursor.work_item += 1
                task.cursor.step_index = next(i for i, s in enumerate(steps) if s.per_work_item)
                task.loops = 0
                return
            task.cursor.work_item = None
        task.cursor.step_index = nxt
        if nxt >= len(steps):
            task.state = TaskState.completed

    # ---- one attempt ---------------------------------------------------------------
    async def _run_attempt(self, attempt: Attempt, step: PipelineStep, url: str, text: str, ctx: dict[str, Any]) -> GateResult | None:
        t0 = time.time()
        try:
            with tracing.agent_observation(f"{attempt.agent} #{attempt.n}") as obs:
                result = await self._send_with_retry(url, text, attempt)
                events = history_to_events(result)
                attempt.summary = summarize(events) | {"seconds": round(time.time() - t0, 2)}
                attempt.report = final_text(result)
                attempt.a2a_task_id = result.get("id")
                attempt.a2a_state = (result.get("status") or {}).get("state")
                tracing.record_events(events, self.model)
                if attempt.a2a_state != "completed":
                    gate = GateResult(name=step.gate or "a2a", passed=False,
                                      reasons=[f"agent ended in state {attempt.a2a_state!r}: {(attempt.report or '')[:200]}"],
                                      feedback=f"The previous attempt ended in state {attempt.a2a_state!r}. {(attempt.report or '')[:500]}")
                else:
                    gate = gates.evaluate(step.gate, events, attempt.report or "", ctx)
                if step.gate == "testing_verdict":
                    attempt.verdict = gates.parse_verdict(attempt.report)
                attempt.gate = gate
                attempt.state = TaskState.completed if gate.passed else TaskState.failed
                if obs is not None:
                    obs.update(input=text[:4000], output=attempt.report, metadata={**attempt.summary, "step": step.step, "gate": gate.model_dump(exclude={"artifact"})})
        except Exception as exc:
            log.exception("attempt %d (%s) failed", attempt.n, attempt.agent)
            attempt.state = TaskState.failed
            attempt.error = f"{type(exc).__name__}: {exc}"
            attempt.trace_id = tracing.current_trace_id()
            attempt.trace_url = tracing.trace_url(attempt.trace_id)
            return None
        attempt.trace_id = tracing.current_trace_id()
        attempt.trace_url = tracing.trace_url(attempt.trace_id)
        return gate

    async def _send_with_retry(self, url: str, text: str, attempt: Attempt) -> dict[str, Any]:
        client = self.client_factory(url)
        last: Exception | None = None
        for i in range(self.retry_attempts):
            try:
                result = await client.send_task(text)
            except Exception as exc:
                if not is_rate_limited(str(exc)) or i == self.retry_attempts - 1:
                    raise
                last = exc
            else:
                state = (result.get("status") or {}).get("state")
                out = final_text(result)
                transient = state != "completed" and (is_rate_limited(out) or not out.strip())
                if not transient or i == self.retry_attempts - 1:
                    return result
                last = RuntimeError(f"agent ended {state!r} ({'rate-limited' if is_rate_limited(out) else 'no output'}): {out[:120]}")
            attempt.retries += 1
            delay = self.retry_backoff * (i + 1)
            log.warning("rate limited (%s) — retry %d/%d in %.0fs", last, i + 1, self.retry_attempts - 1, delay)
            await self._sleep(delay)
        raise last or RuntimeError("unreachable")

    async def _save(self, task: Task) -> None:
        task.touch()
        await self.repo.save(task)
