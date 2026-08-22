"""The orchestration engine: a deterministic loop over the declared pipeline.

    queued ─► [step 1: agent] ─gate─► [step 2: agent] ─gate─► … ─► completed
                  ▲                        │ gate failed
                  └── on_fail, loops < max_loops (feedback handed to the next attempt)
                      loops == max_loops ──► escalated   (a human must look; HITL in step 8)
    transport / protocol errors (after rate-limit retries) ──► failed

Every attempt is persisted through the repository as it happens; every task is one
Langfuse trace with one child observation per attempt.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, Protocol

from . import gates, prompts, tracing
from .a2a import A2AClient, final_text, history_to_events, summarize
from .models import Attempt, GateResult, Task, TaskSpec, TaskState, utcnow
from .registry import Pipeline, PipelineStep
from .store import TaskRepository

log = logging.getLogger(__name__)

RATE_LIMIT_MARKERS = ("429", "RESOURCE_EXHAUSTED", "rate limit", "Rate limit")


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
        task = Task(spec=spec, max_loops=spec.max_loops if spec.max_loops is not None else self.pipeline.max_loops)
        await self.repo.save(task)
        return task

    def _steps_for(self, task: Task) -> list[PipelineStep]:
        if task.spec.agent:  # ad-hoc single-agent run, no gate, no loop
            return [PipelineStep(step=task.spec.agent, agent=task.spec.agent)]
        return self.pipeline.steps

    async def run_task(self, task_id: str) -> Task:
        task = await self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        if task.state is not TaskState.queued:
            return task

        steps = self._steps_for(task)
        hard_cap = 2 * task.max_loops + len(steps) + 1
        idx, feedback = 0, None
        task.state = TaskState.running
        await self._save(task)

        with tracing.task_trace(
            "orchestrate-task",
            tags=["orchestrator", "step-5"] + [s.agent for s in steps],
            metadata={"task_id": task.id, "project": task.spec.project, "max_loops": task.max_loops},
        ) as root:
            while idx < len(steps):
                step = steps[idx]
                agent = self.pipeline.agent(step.agent)
                if agent is None:
                    task.state = TaskState.failed
                    task.attempts.append(Attempt(n=len(task.attempts) + 1, step=step.step, agent=step.agent,
                                                 state=TaskState.failed, finished_at=utcnow(),
                                                 error=f"unknown agent {step.agent!r} (not in the declared pipeline)"))
                    break
                if len(task.attempts) >= hard_cap:
                    task.state = TaskState.failed
                    task.attempts[-1].error = (task.attempts[-1].error or "") + f" | attempt cap {hard_cap} reached"
                    break

                text = prompts.text_for(step, task.spec, feedback)
                attempt = Attempt(n=len(task.attempts) + 1, step=step.step, agent=step.agent, input_context=feedback)
                task.attempts.append(attempt)
                await self._save(task)

                gate = await self._run_attempt(attempt, step, agent.a2a_url, text)
                attempt.finished_at = utcnow()
                await self._save(task)

                if attempt.state is TaskState.failed and gate is None:  # transport/protocol failure
                    task.state = TaskState.failed
                    break
                if gate.passed:
                    idx, feedback = idx + 1, None
                    continue
                # gate failed → loop back or escalate
                if step.on_fail is not None and task.loops < task.max_loops:
                    task.loops += 1
                    feedback = gate.feedback or "; ".join(gate.reasons)
                    idx = self.pipeline.step_index(step.on_fail) if not task.spec.agent else idx
                    log.info("task %s: gate %s failed at %s → loop %d/%d back to %s", task.id, gate.name, step.step,
                             task.loops, task.max_loops, step.on_fail)
                    continue
                if step.on_fail is not None:
                    task.state = TaskState.escalated
                    task.escalation = {
                        "reason": f"{gate.name} failed {task.loops + 1} times (max_loops={task.max_loops})",
                        "step": step.step, "attempts": len(task.attempts),
                        "feedback": gate.feedback or "; ".join(gate.reasons),
                    }
                else:
                    task.state = TaskState.failed
                    task.attempts[-1].error = f"gate {gate.name} failed: " + "; ".join(gate.reasons)
                break
            else:
                task.state = TaskState.completed

            if root is not None:
                last = task.last_attempt
                root.update(input=task.spec.goal, output=(last.report if last and task.state is TaskState.completed else task.escalation or (last.error if last else None)),
                            metadata={"state": task.state, "loops": task.loops, "attempts": len(task.attempts)})

        task.touch()
        await self._save(task)
        tracing.flush()
        log.info("task %s → %s after %d attempt(s), %d loop(s)", task.id, task.state, len(task.attempts), task.loops)
        return task

    # ---- one attempt ---------------------------------------------------------------
    async def _run_attempt(self, attempt: Attempt, step: PipelineStep, url: str, text: str) -> GateResult | None:
        """Call the agent (with rate-limit retries), evaluate the step's gate. Returns None on transport failure."""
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
                    gate = gates.evaluate(step.gate, events, attempt.report or "")
                if step.gate == "testing_verdict":
                    attempt.verdict = gates.parse_verdict(attempt.report)
                attempt.gate = gate
                attempt.state = TaskState.completed if gate.passed else TaskState.failed
                if obs is not None:
                    obs.update(input=text, output=attempt.report,
                               metadata={**attempt.summary, "step": step.step, "gate": gate.model_dump()})
        except Exception as exc:  # transport / protocol errors → failed attempt, service keeps running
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
        """A2A message/send; on rate limiting (exception or a failed task whose text says 429) back off and retry."""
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
                text = final_text(result)
                # a failed task that says 429 — or says nothing at all (kagent keeps the 429 in its own log) — is
                # treated as transient and retried; a failed task with a real explanation is the agent's verdict
                transient = state != "completed" and (is_rate_limited(text) or not text.strip())
                if not transient or i == self.retry_attempts - 1:
                    return result
                last = RuntimeError(f"agent ended {state!r} ({'rate-limited' if is_rate_limited(text) else 'no output'}): {text[:120]}")
            attempt.retries += 1
            delay = self.retry_backoff * (i + 1)
            log.warning("rate limited (%s) — retry %d/%d in %.0fs", last, i + 1, self.retry_attempts - 1, delay)
            await self._sleep(delay)
        raise last or RuntimeError("unreachable")

    async def _save(self, task: Task) -> None:
        task.touch()
        await self.repo.save(task)
