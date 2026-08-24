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
import os
import time
from datetime import timedelta
from typing import Any, Awaitable, Callable, Protocol

from . import gates, hitl, memory as memmod, policy, prompts, tracing
from .events import EventHub
from .a2a import A2AClient, final_text, history_to_events, summarize
from .memory import ProjectNote
from .models import Attempt, Decision, Event, GateResult, Pending, Task, TaskSpec, TaskState, ToolDecision, ToolRequest, utcnow
from .registry import Pipeline, PipelineStep
from .store import TaskRepository
from .workspace import NullWorkspace, WorkspaceError, clone_relative

log = logging.getLogger(__name__)

RATE_LIMIT_MARKERS = ("429", "RESOURCE_EXHAUSTED", "rate limit", "Rate limit")
GLITCH_MARKERS = ("Malformed function call",)  # Gemini emitting a tool call as text (big JSON args) — kagent marks the task failed
ACTIVE = (TaskState.queued, TaskState.running)
PAUSED = "paused"  # _run_attempt outcome: the agent waits for a human's answer to a gated tool call
MAX_PAUSES_PER_ATTEMPT = 20
RESUME_ATTEMPTS = 6  # the agent pod may be restarting while we resume (its session lives in the kagent controller)
TRANSPORT_MARKERS = ("connection refused", "failed to send HTTP request", "Connection reset", "timed out", "-32603",
                     "ConnectError", "ReadTimeout", "RemoteProtocolError", "Name or service not known")


class AgentClient(Protocol):
    async def send_task(self, text: str, blocking: bool = True) -> dict[str, Any]: ...


ClientFactory = Callable[[str], AgentClient]
Sleeper = Callable[[float], Awaitable[None]]


def _tool_line(e: dict[str, Any]) -> str:
    """`write_file sample-project/calc.py` / `run_pytest sample-project — 2 failed, 3 passed` style."""
    args = e.get("args") or {}
    name = e.get("name", "tool")
    target = str((args.get("message") if name == "git_commit" else args.get("path")) or args.get("path") or args.get("message") or "")
    if len(target) > 80:
        target = target[:77] + "…"
    resp = e.get("response")
    tail = ""
    if name == "run_pytest" and isinstance(resp, dict) and resp.get("summary"):
        tail = f" — {resp['summary']}"
    elif name == "git_commit" and isinstance(resp, dict) and resp.get("commit"):
        tail = f" → {resp['commit']}"
    return f"{name} {target}{tail}".strip()


def is_rate_limited(text: str | None) -> bool:
    return bool(text) and any(m in text for m in RATE_LIMIT_MARKERS)


def is_transport_error(exc_or_text: Exception | str | None) -> bool:
    """The agent could not be reached (pod restarting, connection refused/reset, timeout) — retryable, not a verdict."""
    if isinstance(exc_or_text, Exception):
        text = f"{type(exc_or_text).__name__}: {exc_or_text}"
    else:
        text = exc_or_text or ""
    return any(m in text for m in TRANSPORT_MARKERS)


class Orchestrator:
    def __init__(
        self,
        repo: TaskRepository,
        pipeline: Pipeline,
        client_factory: ClientFactory | None = None,
        model: str = "gemini-2.5-flash",
        retry_attempts: int = 3,
        retry_backoff: float = 30.0,
        sleep: Sleeper = asyncio.sleep,
        live_status: bool = True,
        workspace: Any | None = None,
    ) -> None:
        self.repo = repo
        self.pipeline = pipeline
        self.client_factory: ClientFactory = client_factory or (lambda url: A2AClient(url))
        self.model = model
        self.retry_attempts = retry_attempts
        self.retry_backoff = retry_backoff
        self._sleep = sleep
        self.hub = EventHub()
        self.live_status = live_status
        self._last_status: dict[str, str] = {}
        # step 11: the git-backed workspace (per-task clones) — NullWorkspace keeps the shared-directory behaviour
        self.workspace = workspace if workspace is not None else NullWorkspace()
        self.target_repo = os.environ.get("TARGET_REPO") or None
        self.target_base = os.environ.get("TARGET_BASE") or None

    # ---- commands -------------------------------------------------------------
    async def create(self, spec: TaskSpec) -> Task:
        name = "eval" if spec.eval else ("adhoc" if spec.agent else (spec.pipeline or "code"))
        if name == "eval":
            self._eval_step(spec.eval.step)  # KeyError for unknown steps → 422 in the API
        elif name != "adhoc":
            self.pipeline.steps_for(name)  # KeyError for unknown pipelines → 422 in the API
        task = Task(spec=spec)
        task.cursor.pipeline = name
        task.max_loops = spec.max_loops if spec.max_loops is not None else (self.pipeline.max_loops(name) if name not in ("adhoc", "eval") else 0)
        if spec.eval is not None:
            task.artifacts = spec.eval.artifacts.model_copy(deep=True)
            task.cursor.work_item = spec.eval.work_item
            if spec.eval.files_allowed and task.artifacts.plan is None and spec.eval.work_item is None:
                # implement/verify without a plan item: a one-item plan carries the scope
                task.artifacts.plan = {"tasks": [{"id": "E1", "title": spec.goal, "description": spec.goal,
                                                  "files_allowed": list(spec.eval.files_allowed), "acceptance_criteria": [], "depends_on": []}]}
                task.cursor.work_item = 0
        if self.workspace.enabled:  # step 11: the task's own clone (raises WorkspaceError → the API answers 502, nothing is created)
            ws = await self.workspace.create(task.id, self.target_repo, self.target_base)
            task.workspace, task.repo, task.branch = ws.get("dir") or f"tasks/{task.id}", ws.get("repo"), ws.get("branch")
            task.workspace_head, task.branch_url = ws.get("head"), ws.get("branch_url")
            files = clone_relative(spec.setup, spec.project)
            if files:
                applied = await self.workspace.apply(task.id, files)
                task.workspace_head = applied.get("head") or task.workspace_head
        await self.repo.save(task)
        src = "eval" if spec.eval else (spec.request.source if spec.request else "api")
        await self._event("filed", task, "you" if src == "ui" else "system",
                          f"{'feature request' if spec.request else 'task'} from the {src} — pipeline {name}"
                          + (", auto_approve on" if spec.auto_approve else "")
                          + (f" — clone of {task.repo} on {task.branch}" if task.workspace else "")
                          + (f", {len(spec.setup)} setup file(s) committed" if task.workspace and spec.setup else ""),
                          {"pipeline": name, "source": src, "goal": (spec.goal or "")[:200], "branch": task.branch, "repo": task.repo})
        return task

    async def run_task(self, task_id: str) -> Task:
        """Advance until the task stops (approval, end, failure, escalation)."""
        task = await self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        while task.state in ACTIVE:
            task = await self.advance(task_id)
        return task

    async def decide(self, task_id: str, decision: str, comment: str | None = None, from_step: str | None = None) -> Task:
        task = await self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        step_name = task.pending.step if task.pending else (task.escalation or {}).get("step", "")
        attempt_n = task.pending.attempt_n if task.pending else (task.last_attempt.n if task.last_attempt else None)
        rec = Decision(step=step_name, attempt_n=attempt_n, decision=decision, comment=comment, from_step=from_step)  # type: ignore[arg-type]
        if task.pending is not None and task.pending.kind == "tool":
            return await self._decide_tool(task, decision, comment, rec)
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
            if from_step:
                self._rewind(task, from_step)  # hierarchical escalation: send it back to an earlier agent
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
        text = {"approve": f"approved after {step_name}", "changes": f"changes requested after {step_name}",
                "retry": f"retrying after escalation{' from ' + from_step if from_step else ''}", "cancel": "rejected — task cancelled"}[decision]
        self._status(task, text)
        await self._event(decision, task, "you", text + (f' — "{comment[:160]}"' if comment else " — no note"),
                          {"step": step_name, "attempt_n": attempt_n, "from_step": from_step})
        if decision in ("changes", "retry") and comment:  # step 11: a reviewer's note is project memory
            await self._remember(task, "reviewer", f"{from_step or step_name}: {comment}", from_step or step_name)
        if task.state is TaskState.completed:
            await self._complete(task)
        return task

    def _rewind(self, task: Task, from_step: str) -> None:
        """Move the cursor back to `from_step` (retry from an earlier agent); artifacts produced from that step on are
        dropped so the re-run regenerates them; the work item is kept only inside the per-work-item block."""
        steps = self._steps(task)
        idx = next((i for i, st in enumerate(steps) if st.step == from_step), None)
        if idx is None:
            raise ValueError(f"retry: unknown step {from_step!r} for pipeline {task.cursor.pipeline!r}")
        if idx > task.cursor.step_index:
            raise ValueError(f"retry: {from_step!r} is after the current step {steps[task.cursor.step_index].step!r}")
        for st in steps[idx:]:
            if st.artifact_kind:
                task.artifacts.set(st.artifact_kind, None)  # type: ignore[arg-type]
        task.cursor.step_index = idx
        if not steps[idx].per_work_item:
            task.cursor.work_item = None

    async def _decide_tool(self, task: Task, decision: str, comment: str | None, rec: Decision) -> Task:
        """A human answers a gated tool call. approve → the agent run resumes and the tool executes; changes (comment
        required) → the run resumes with the rejection and the agent adapts; cancel → the task ends (kagent keeps its
        paused task record; nothing runs). The resume itself happens in advance(), so it survives a restart in between."""
        pend = task.pending
        assert pend is not None and pend.tool is not None
        if task.state is not TaskState.awaiting_approval:
            raise ValueError(f"{decision}: task is {task.state}, not awaiting_approval")
        rec.kind, rec.tool = "tool", pend.tool.name
        if decision == "approve":
            pend.resolution, pend.resolution_reason = "approve", comment
            task.state = TaskState.running
            text = f"{pend.tool.name} allowed by the reviewer"
        elif decision == "changes":
            if not comment:
                raise ValueError("changes: a reason for rejecting the tool call is required (the agent gets it)")
            pend.resolution, pend.resolution_reason = "reject", comment
            task.state = TaskState.running
            text = f"{pend.tool.name} rejected by the reviewer: {comment[:120]}"
        elif decision == "cancel":
            attempt = task.attempts[pend.attempt_n - 1]
            attempt.state, attempt.finished_at = TaskState.failed, utcnow()
            attempt.error = f"cancelled by the reviewer while waiting for approval of {pend.tool.name}"
            attempt.approvals.append(ToolDecision(tool=pend.tool.name, args_digest=hitl.args_digest(pend.tool.args),
                                                  decision="reject", reason="task cancelled"))
            task.pending = None
            task.state = TaskState.cancelled
            text = "rejected — task cancelled"
        elif decision == "retry":
            raise ValueError("retry: the task is waiting for a tool decision, not escalated (approve / changes / cancel)")
        else:
            raise ValueError(f"unknown decision {decision!r}")
        task.decisions.append(rec)
        await self._save(task)
        self._status(task, text)
        await self._event(decision, task, "you", text, {"tool": pend.tool.name, "attempt_n": pend.attempt_n, "kind": "tool"})
        return task

    async def recover(self) -> list[str]:
        """After a restart: `running` tasks get their open attempt failed and are re-scheduled at the cursor (except a
        task paused on a tool decision the human already answered: that one resumes), `queued` tasks that never started
        are re-kicked, and a git-backed task adopts its clone's HEAD as the accepted head — a crash between the
        workspace accept (commit + push) and the task save would otherwise leave a stale head whose later rollback
        rewinds the clone behind the already-pushed remote branch."""
        ids: list[str] = []
        for task in await self.repo.list():
            if task.state not in (TaskState.running, TaskState.queued):
                continue
            if task.state is TaskState.running:
                last = task.last_attempt
                paused = task.pending is not None and task.pending.kind == "tool" and task.pending.resolution is not None
                if last is not None and last.finished_at is None and not paused:
                    last.state = TaskState.failed
                    last.error = "interrupted by an orchestrator restart"
                    last.finished_at = utcnow()
            if self._git_backed(task):
                try:
                    st = await self.workspace.status(task.id)
                    head = st.get("head")
                    if head and head != task.workspace_head:
                        await self._event("workspace", task, "orchestrator",
                                          f"recovered the accepted head from the clone: {head[:7]} (the record had {(task.workspace_head or '?')[:7]})",
                                          {"op": "recover-head", "head": head, "recorded": task.workspace_head})
                        task.workspace_head = head
                except WorkspaceError as exc:
                    log.warning("task %s: could not reconcile the workspace head after restart: %s", task.id, exc)
            await self._save(task)
            ids.append(task.id)
        return ids

    # ---- audit events ---------------------------------------------------------------------
    async def _event(self, kind: str, task: Task | None, actor: str, text: str, data: dict[str, Any] | None = None) -> None:
        """One persisted audit row + an SSE `event` frame. Never lets persistence trouble break the engine."""
        trace_url = None
        if task is not None:
            last = task.last_attempt
            trace_url = (last.trace_url if last else None) or tracing.trace_url(task.trace_id)
        ev = Event(kind=kind, task_id=task.id if task else None, actor=actor, text=text[:500], data=data or {}, trace_url=trace_url)
        try:
            ev = await self.repo.append_event(ev)
        except Exception as exc:
            log.warning("could not persist audit event (%s): %s", kind, exc)
        self.hub.publish({"type": "event", "event": ev.model_dump(mode="json")})

    # ---- live status -----------------------------------------------------------------
    def _status(self, task: Task, text: str) -> None:
        if self._last_status.get(task.id) == text:  # e.g. a tool echo that adds nothing to the call line
            return
        self._last_status[task.id] = text
        self.hub.publish({"type": "status", "task_id": task.id, "text": text})

    @staticmethod
    def _verb(step: PipelineStep, task: Task) -> str:
        item = task.work_item()
        where = f" on item {task.cursor.work_item + 1}" if task.cursor.work_item is not None else ""
        label = f" ({item.get('id')} {item.get('title')})" if item else ""
        return {
            "spec": "drafting the spec", "adr": "writing the ADR", "plan": "breaking the ADR into work items",
        }.get(step.artifact_kind or "", "verifying" + where + label if step.gate == "testing_verdict" else "implementing" + where + label)

    # ---- the engine -------------------------------------------------------------
    def _eval_step(self, name: str) -> PipelineStep:
        """The declared step `name` (first pipeline that has it), cloned for an unattended single-attempt run."""
        for pipeline in ("feature", "code", *sorted(self.pipeline.pipelines)):
            for st in self.pipeline.pipelines.get(pipeline, []):
                if st.step == name:
                    # one attempt, no approval, no loop, and no walk over the plan's other work items
                    return st.model_copy(update={"approval": False, "on_fail": None, "per_work_item": False})
        raise KeyError(f"unknown step {name!r} (known: {sorted({s.step for steps in self.pipeline.pipelines.values() for s in steps})})")

    def _steps(self, task: Task) -> list[PipelineStep]:
        if task.cursor.pipeline == "adhoc":
            return [PipelineStep(step=task.spec.agent or "adhoc", agent=task.spec.agent or "")]
        if task.cursor.pipeline == "eval" and task.spec.eval is not None:
            return [self._eval_step(task.spec.eval.step)]
        return self.pipeline.steps_for(task.cursor.pipeline)

    async def advance(self, task_id: str) -> Task:
        task = await self.repo.get(task_id)
        if task is None:
            raise KeyError(task_id)
        if task.state not in ACTIVE:
            return task
        if task.pending is not None and task.pending.kind == "tool" and task.pending.resolution is not None:
            return await self._resume_attempt(task)  # a human answered a gated tool call
        steps = self._steps(task)
        task.state = TaskState.running
        if task.cursor.step_index >= len(steps):  # resumed after the final approval
            task.state = TaskState.completed
            await self._save(task)
            await self._complete(task)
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
            self._status(task, f"attempt cap {hard_cap} reached — task failed")
            await self._event("failed", task, "orchestrator", f"attempt cap {hard_cap} reached — task failed",
                              {"attempts": len(task.attempts), "cap": hard_cap})
            tracing.flush()
            return task

        feedback, task.feedback = task.feedback, None
        if task.workspace and step.gate != "testing_verdict" and not any(a.step == step.step and a.work_item == task.cursor.work_item for a in task.attempts):
            task.workspace_base = task.workspace_head  # first attempt of this step (for this item): Testing diffs against this state
        text = prompts.text_for(step, task, feedback, await self._notes(task))
        attempt = Attempt(n=len(task.attempts) + 1, step=step.step, agent=step.agent, work_item=task.cursor.work_item, input_context=feedback)
        task.attempts.append(attempt)
        await self._save(task)
        self._status(task, f"{step.agent} · {self._verb(step, task)}" + (" — with feedback from the last attempt" if feedback else ""))

        ctx = self._gate_ctx(task, step)
        gate = await self._traced_attempt(task, step, attempt, agent.a2a_url, text, ctx)
        return await self._finish_attempt(task, step, attempt, gate)

    async def _resume_attempt(self, task: Task) -> Task:
        """Continue the attempt that paused on a gated tool call, with the reviewer's answer."""
        pend = task.pending
        assert pend is not None and pend.tool is not None and pend.resolution is not None
        steps = self._steps(task)
        step = steps[task.cursor.step_index]
        attempt = task.attempts[pend.attempt_n - 1]
        agent = self.pipeline.agent(step.agent)
        approve = pend.resolution == "approve"
        attempt.approvals.append(ToolDecision(tool=pend.tool.name, args_digest=hitl.args_digest(pend.tool.args),
                                              decision="approve" if approve else "reject", reason=pend.resolution_reason))
        task.pending = None
        task.state = TaskState.running
        await self._save(task)
        self._status(task, f"{step.agent} · resuming after the reviewer {'allowed' if approve else 'rejected'} {pend.tool.name}")
        await self._event("resume", task, "orchestrator", f"resumed {step.agent} after the reviewer {'allowed' if approve else 'rejected'} {pend.tool.name}",
                          {"tool": pend.tool.name, "attempt_n": attempt.n, "approved": approve})
        if agent is None or not pend.a2a_task_id:
            attempt.state, attempt.error = TaskState.failed, "cannot resume: no agent or A2A task id recorded"
            return await self._finish_attempt(task, step, attempt, None)
        ctx = self._gate_ctx(task, step)
        gate = await self._traced_attempt(task, step, attempt, agent.a2a_url, attempt.input_context or "", ctx,
                                          resume=(approve, pend.resolution_reason, pend.a2a_task_id, pend.context_id))
        if gate is None and is_transport_error(attempt.error):
            # the agent could not be reached even after retries: keep the reviewer's ask open instead of a dead task
            attempt.state, attempt.error, attempt.finished_at = TaskState.running, None, None
            attempt.approvals.pop()  # recorded again when the decision is re-applied
            task.pending = pend.model_copy(update={"resolution": None, "resolution_reason": None})
            task.state = TaskState.awaiting_approval
            await self._save(task)
            self._status(task, f"{step.agent} could not be reached to resume — the ask to {pend.tool.name} is still open, decide again")
            return task
        return await self._finish_attempt(task, step, attempt, gate)

    async def _traced_attempt(self, task: Task, step: PipelineStep, attempt: Attempt, url: str, text: str, ctx: dict[str, Any],
                              resume: tuple[bool, str | None, str, str | None] | None = None) -> GateResult | str | None:
        tags = ["orchestrator", "step-6", task.cursor.pipeline, step.agent]
        metadata: dict[str, Any] = {"task_id": task.id, "project": task.spec.project, "workspace": task.workspace or "",
                                    "branch": task.branch or "", "step": step.step, "attempt": attempt.n}
        if task.spec.eval is not None:
            ev = task.spec.eval
            tags += ["eval"] + ([f"eval:{ev.run}"] if ev.run else []) + ([f"dataset:{ev.dataset}"] if ev.dataset else [])
            metadata |= {"dataset": ev.dataset or "", "item": ev.item or "", "run": ev.run or ""}
        with tracing.task_trace("orchestrate-task", tags=tags, metadata=metadata,
                                trace_id=task.trace_id, parent_span_id=task.trace_span_id) as root:
            if task.trace_id is None:
                if root is not None:
                    task.trace_id, task.trace_span_id = getattr(root, "trace_id", None), getattr(root, "id", None)
                else:
                    task.trace_id = tracing.current_trace_id()  # None without Langfuse; the demo mints one
            gate = await self._run_attempt(attempt, step, url, text, ctx, task, resume=resume)
            if root is not None:
                root.update(input=text[:2000], output=attempt.report or attempt.error,
                            metadata={"step": step.step, "attempt": attempt.n,
                                      "gate": gate.model_dump() if isinstance(gate, GateResult) else gate})
        return gate

    async def _finish_attempt(self, task: Task, step: PipelineStep, attempt: Attempt, gate: GateResult | str | None) -> Task:
        persisted = await self.repo.get(task.id)
        if persisted is not None and persisted.state is TaskState.cancelled:
            # the reviewer cancelled while this attempt ran; saving our in-memory state would resurrect the task
            if len(persisted.attempts) >= attempt.n:
                a = persisted.attempts[attempt.n - 1]
                a.state, a.finished_at = TaskState.cancelled, utcnow()
                a.error = "the task was cancelled while this attempt was running"
            await self._save(persisted)
            log.info("task %s: attempt %d finished after a cancel — result dropped", task.id, attempt.n)
            return persisted
        if gate == PAUSED:  # waiting for a human's answer to a gated tool call — nothing else moves
            await self._save(task)
            log.info("task %s: attempt %d %s/%s paused for tool approval (%s)", task.id, attempt.n, step.step, step.agent,
                     task.pending.tool.name if task.pending and task.pending.tool else "?")
            return task
        attempt.finished_at = utcnow()

        events: list[tuple[str, str, str, dict[str, Any]]] = []  # (kind, actor, text, data) — persisted after the save
        if isinstance(gate, GateResult) and gate.passed:  # step 11: the accepted tree is committed (and pushed) first
            error = await self._accept(task, step, attempt, events)
            if error is not None:
                gate, attempt.state, attempt.error = None, TaskState.failed, error
        if gate is None:  # transport/protocol failure (or the workspace refused the accepted tree)
            task.state = TaskState.failed
            self._status(task, f"{step.agent} · failed: {(attempt.error or '')[:120]}")
            events.append(("failed", "orchestrator", f"attempt {attempt.n} failed: {(attempt.error or '')[:200]}", {"step": step.step, "attempt_n": attempt.n}))
        elif gate.passed:
            if step.artifact_kind and gate.artifact is not None:
                attempt.artifact = gate.artifact
                task.artifacts.set(step.artifact_kind, gate.artifact)
            events.append(("gate", step.agent, f"{gate.name} passed — {sum(1 for c in gate.checks if c.passed)} of {len(gate.checks)} checks",
                           {"gate": gate.name, "passed": True, "step": step.step, "attempt_n": attempt.n}))
            await self._learn_from_pass(task, step, attempt, gate)
            if step.approval and not task.spec.auto_approve:
                task.state = TaskState.awaiting_approval
                task.pending = Pending(step=step.step, attempt_n=attempt.n, artifact_kind=step.artifact_kind)
                self._status(task, f"waiting for your decision after {step.step}")
                events.append(("pause", "orchestrator", f"awaiting_approval after {step.step}" + (f" — {step.artifact_kind}" if step.artifact_kind else ""),
                               {"step": step.step, "attempt_n": attempt.n}))
            else:
                self._move_forward(task)
                self._status(task, f"{step.agent} · {step.step} passed the {gate.name} gate" + (" — completed" if task.state is TaskState.completed else ""))
                if task.state is TaskState.completed:
                    events.append(("done", "orchestrator", f"completed after {len(task.attempts)} attempts", {"attempts": len(task.attempts)}))
        else:  # gate failed → loop back or escalate (the step's own budget, unless the task overrides it)
            limit = task.spec.max_loops if task.spec.max_loops is not None else step.max_loops
            reason0 = (gate.reasons[0] if gate.reasons else "gate failed")[:160]
            error = await self._rollback(task, step, attempt, events)  # step 11: the rejected attempt leaves no trace
            if error is not None:
                task.state = TaskState.failed
                attempt.error = error
                self._status(task, f"{step.agent} · failed: {error[:120]}")
                events.append(("failed", "orchestrator", f"attempt {attempt.n} failed: {error[:200]}", {"step": step.step, "attempt_n": attempt.n}))
            elif step.on_fail is not None and task.loops < limit:
                task.loops += 1
                task.feedback = gate.feedback or "; ".join(gate.reasons)
                if task.cursor.pipeline != "adhoc":
                    task.cursor.step_index = self.pipeline.step_index(task.cursor.pipeline, step.on_fail)
                log.info("task %s: gate %s failed at %s → loop %d/%d back to %s", task.id, gate.name, step.step,
                         task.loops, task.max_loops, step.on_fail)
                self._status(task, f"{step.agent} · {reason0[:90]} — sending back to {step.on_fail} (attempt {task.loops + 1}/{limit + 1})")
                events.append(("gate", step.agent, f"{gate.name} failed — {reason0} → loop {task.loops + 1}/{limit + 1}",
                               {"gate": gate.name, "passed": False, "step": step.step, "attempt_n": attempt.n, "reasons": gate.reasons[:5]}))
            elif step.on_fail is not None:
                task.state = TaskState.escalated
                task.escalation = {"reason": f"{gate.name} failed {task.loops + 1} times (max_loops={limit})",
                                   "step": step.step, "attempts": len(task.attempts),
                                   "feedback": gate.feedback or "; ".join(gate.reasons)}
                task.feedback = gate.feedback or "; ".join(gate.reasons)
                self._status(task, f"escalated after {step.step}: {(gate.reasons[0] if gate.reasons else '')[:90]} — your turn")
                events.append(("gate", step.agent, f"{gate.name} failed — {reason0}",
                               {"gate": gate.name, "passed": False, "step": step.step, "attempt_n": attempt.n, "reasons": gate.reasons[:5]}))
                events.append(("escalate", "orchestrator", f"{task.loops + 1} consecutive failures at {step.step} — handed to you",
                               {"step": step.step, "loops": task.loops, "max_loops": limit}))
            else:
                task.state = TaskState.failed
                attempt.error = f"gate {gate.name} failed: " + "; ".join(gate.reasons)
                self._status(task, f"{step.agent} · gate {gate.name} failed — task failed")
                events.append(("failed", "orchestrator", f"gate {gate.name} failed at {step.step} — no loop configured, task failed",
                               {"gate": gate.name, "step": step.step}))
        await self._save(task)
        for kind, actor, text, data in events:
            await self._event(kind, task, actor, text, data)
        if task.state is TaskState.completed:
            await self._complete(task)
        if task.state not in ACTIVE:
            tracing.flush()
        log.info("task %s: attempt %d %s/%s → %s (task %s, cursor %s)", task.id, attempt.n, step.step, step.agent,
                 attempt.state, task.state, task.cursor.model_dump())
        return task

    def _gate_ctx(self, task: Task, step: PipelineStep) -> dict[str, Any]:
        item = task.work_item() or {}
        allowed = item.get("files_allowed") or (task.spec.eval.files_allowed if task.spec.eval else []) or []
        return {"project": task.project_dir(), "artifact_path": step.artifact_path, "files_allowed": list(allowed)}

    # ---- step 11: the git-backed workspace ---------------------------------------------------------
    def _git_backed(self, task: Task) -> bool:
        return bool(self.workspace.enabled and task.workspace and not task.workspace_removed)

    async def _accept(self, task: Task, step: PipelineStep, attempt: Attempt, events: list[tuple[str, str, str, dict[str, Any]]]) -> str | None:
        """A passed gate: commit what the agents left in the clone and push it when the task's git mode is remote.
        Returns an error text when the workspace refused — the attempt then fails (never a silent dirty tree)."""
        if not self._git_backed(task):
            return None
        writes = list((attempt.summary or {}).get("writes") or [])
        push = task.spec.git == "remote"
        where = f"{step.step}" + (f" item {task.cursor.work_item + 1}" if task.cursor.work_item is not None else "")
        message = f"asdlc: {where} accepted (attempt {attempt.n}, gate {step.gate or 'none'}) — {(task.spec.goal or '')[:60]}"
        try:
            res = await self.workspace.accept(task.id, message, push=push)
        except WorkspaceError as exc:
            return f"workspace accept failed after {step.step}: {exc}"
        task.workspace_head = res.get("head") or task.workspace_head
        if res.get("pushed"):
            task.branch_url = res.get("branch_url") or task.branch_url
        text = (f"accepted {where} → {'pushed ' + (task.branch or 'the branch') if res.get('pushed') else 'committed in the clone'}"
                f" @ {(task.workspace_head or '')[:7]}" + (f" — {len(writes)} file(s) by {attempt.agent}" if writes else "")
                + ("" if res.get("committed", True) else " (nothing new to commit)"))
        events.append(("workspace", "orchestrator", text, {"op": "accept", "step": step.step, "attempt_n": attempt.n, "head": task.workspace_head,
                                                           "pushed": bool(res.get("pushed")), "writes": writes[:20]}))
        return None

    async def _rollback(self, task: Task, step: PipelineStep, attempt: Attempt, events: list[tuple[str, str, str, dict[str, Any]]]) -> str | None:
        """A failed gate: reset the clone to the last accepted commit so the next attempt starts clean. Nothing to do
        when the attempt touched nothing (a Testing run); an unreachable workspace fails the attempt."""
        if not self._git_backed(task):
            return None
        summary = attempt.summary or {}
        writes, commits = list(summary.get("writes") or []), list(summary.get("commits") or [])
        if not writes and not commits:
            return None
        try:
            res = await self.workspace.reset(task.id, task.workspace_head)
        except WorkspaceError as exc:
            return f"workspace reset failed after {step.step}: {exc}"
        task.rollbacks.append({"attempt_n": attempt.n, "step": step.step, "to": task.workspace_head, "from": res.get("before"),
                               "writes": writes[:20], "commits": commits[:10], "at": utcnow().isoformat()})
        text = (f"rolled back attempt {attempt.n} ({step.step}) to {(task.workspace_head or 'HEAD')[:7]} — "
                f"{len(writes)} file(s) and {len(commits)} commit(s) discarded")
        events.append(("workspace", "orchestrator", text, {"op": "reset", "step": step.step, "attempt_n": attempt.n, "to": task.workspace_head,
                                                           "writes": writes[:20], "commits": commits[:10]}))
        return None

    async def _complete(self, task: Task) -> None:
        """The task is done: remember what landed, open (or refresh) the branch's draft pull request."""
        prefix = f"{task.project_dir()}/"
        written = sorted({w[len(prefix):] if w.startswith(prefix) else w for a in task.attempts if a.gate and a.gate.passed
                          for w in (a.summary or {}).get("writes") or []})
        await self._remember(task, "history", memmod.history_note(task.artifacts.spec, task.artifacts.adr, task.spec.goal, written), "done")
        if not self._git_backed(task) or task.spec.git != "remote":
            return
        title, body = prompts.pr_text(task)
        try:
            pr = await self.workspace.pull_request(task.id, title, body, base=self.target_base, draft=True)
        except WorkspaceError as exc:
            log.warning("task %s: pull request not opened: %s", task.id, exc)
            await self._event("pr", task, "orchestrator", f"pull request not opened — the branch {task.branch} is pushed: {str(exc)[:300]}",
                              {"error": str(exc)[:300], "branch": task.branch, "branch_url": task.branch_url})
            return
        task.pr_url, task.pr_number = pr.get("url"), pr.get("number")
        await self._save(task)
        verb = "opened" if pr.get("created") else "updated"
        self._status(task, f"draft pull request #{task.pr_number} {verb} — {task.pr_url}")
        await self._event("pr", task, "orchestrator", f"draft pull request #{task.pr_number} {verb}: {task.pr_url}",
                          {"url": task.pr_url, "number": task.pr_number, "branch": task.branch, "created": bool(pr.get("created"))})

    async def gc_workspaces(self, older_than_hours: float = 24.0) -> dict[str, Any]:
        """Remove the clones of finished tasks (completed / failed / cancelled) untouched for `older_than_hours`."""
        if not self.workspace.enabled:
            return {"enabled": False, "removed": [], "errors": []}
        cutoff = utcnow() - timedelta(hours=older_than_hours)
        removed: list[str] = []
        errors: list[str] = []
        for t in await self.repo.list():
            if not t.workspace or t.workspace_removed or t.state not in (TaskState.completed, TaskState.failed, TaskState.cancelled):
                continue
            if t.updated_at > cutoff:
                continue
            try:
                await self.workspace.remove(t.id)
            except WorkspaceError as exc:
                errors.append(f"{t.id}: {exc}")
                continue
            t.workspace_removed = True
            await self._save(t)
            removed.append(t.id)
            await self._event("workspace", t, "orchestrator", f"clone removed after {older_than_hours:g} h ({t.state}); the branch {t.branch} stays on {t.repo}",
                              {"op": "remove", "branch": t.branch})
        # orphaned clones: a crash between the clone and the first task save leaves a directory no task record knows
        try:
            clones = await self.workspace.list()
        except WorkspaceError as exc:
            errors.append(f"clone listing: {exc}")
            clones = []
        known = {t.id for t in await self.repo.list()}
        now = time.time()
        for c in clones:
            tid = str(c.get("task_id") or "")
            if not tid or tid in known or tid in removed:
                continue
            if now - float(c.get("modified") or now) < older_than_hours * 3600:
                continue
            try:
                await self.workspace.remove(tid)
            except WorkspaceError as exc:
                errors.append(f"{tid}: {exc}")
                continue
            removed.append(tid)
            await self._event("workspace", None, "orchestrator", f"orphaned clone {tid} removed (no task record)", {"op": "remove-orphan", "task_id": tid})
        return {"enabled": True, "removed": removed, "errors": errors, "older_than_hours": older_than_hours}

    # ---- step 11: project memory --------------------------------------------------------------------
    async def _notes(self, task: Task) -> list[ProjectNote]:
        if not task.spec.memory:
            return []
        fn = getattr(self.repo, "list_notes", None)
        if fn is None:
            return []
        try:
            return await fn(task.spec.project, limit=memmod.INJECT)
        except Exception as exc:  # memory is a convenience; the run goes on without it
            log.warning("project notes unavailable: %s", exc)
            return []

    async def _remember(self, task: Task, kind: str, note: str | None, step: str | None = None) -> None:
        if not note or not task.spec.memory:
            return
        fn = getattr(self.repo, "add_note", None)
        if fn is None:
            return
        try:
            saved = await fn(ProjectNote(project=task.spec.project, kind=kind, note=memmod.clip(note), source_task=task.id, source_step=step))  # type: ignore[arg-type]
        except Exception as exc:
            log.warning("could not save a project note: %s", exc)
            return
        if saved.source_task == task.id:  # new (not a duplicate of an older note)
            await self._event("memory", task, "orchestrator", f"noted [{kind}] {saved.note[:220]}", {"kind": kind, "note_id": saved.id, "step": step})

    async def _learn_from_pass(self, task: Task, step: PipelineStep, attempt: Attempt, gate: GateResult) -> None:
        """A step that failed its gate and then passed taught something; an accepted ADR is the project's convention."""
        prev = next((a for a in reversed(task.attempts[:-1]) if a.step == step.step and a.work_item == attempt.work_item), None)
        if prev is not None and prev.gate is not None and not prev.gate.passed and prev.gate.reasons:
            await self._remember(task, "pitfall", f"{step.step}: {prev.gate.reasons[0]}", step.step)
        if step.artifact_kind == "adr" and gate.artifact:
            await self._remember(task, "convention", memmod.adr_note(gate.artifact), step.step)

    def _move_forward(self, task: Task) -> None:
        """Advance the cursor after a passed (and approved) step; handles the per-work-item block."""
        steps = self._steps(task)
        idx = task.cursor.step_index
        step = steps[idx]
        task.feedback = None
        nxt = idx + 1
        # a new step starts with a fresh loop budget — unless the next step's on_fail points back here
        # (implement ↔ verify form one loop group and share the budget)
        # (at the end of the pipeline the count stays as the record of the last loop group)
        inner = nxt < len(steps) and steps[nxt].on_fail is not None and any(s.step == steps[nxt].on_fail for s in steps[: idx + 1])
        if nxt < len(steps) and not inner:
            task.loops = 0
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
    async def _run_attempt(self, attempt: Attempt, step: PipelineStep, url: str, text: str, ctx: dict[str, Any],
                           task: Task | None = None, resume: tuple[bool, str | None, str, str | None] | None = None) -> GateResult | str | None:
        t0 = time.time()

        async def on_progress(e: dict[str, Any]) -> None:
            if task is None:
                return
            if e.get("type") == "approval":
                self._status(task, f"{attempt.agent} · asks to {_tool_line(e)}")
            else:
                self._status(task, f"{attempt.agent} · {_tool_line(e)}")
                if e.get("name") in ("write_file", "git_commit") and e.get("response") is None:
                    await self._event("tool", task, attempt.agent, _tool_line(e), {"tool": e.get("name"), "attempt_n": attempt.n,
                                                                                  "path": (e.get("args") or {}).get("path")})

        try:
            with tracing.agent_observation(f"{attempt.agent} #{attempt.n}") as obs:
                if resume is not None:
                    approve, reason, a2a_task_id, context_id = resume
                    result = await self._resume(self.client_factory(url), a2a_task_id, context_id, approve, reason, on_progress)
                else:
                    result = await self._send_with_retry(url, text, attempt, on_progress)
                result = await self._handle_approvals(result, attempt, step, url, ctx, task, on_progress)
                if result is None:
                    return PAUSED
                events = history_to_events(result)
                attempt.summary = summarize(events) | {"seconds": round(time.time() - t0, 2)}
                attempt.report = final_text(result)
                attempt.a2a_task_id = result.get("id")
                attempt.a2a_state = (result.get("status") or {}).get("state")
                run = gates.last_pytest(events)
                if run is not None:
                    resp = run.get("response") if isinstance(run.get("response"), dict) else {}
                    attempt.evidence = {"pytest": {"passed": bool(resp.get("passed")), "summary": str(resp.get("summary") or "")[:300],
                                                   "output_tail": str(resp.get("output_tail") or "")[:4000]}}
                tracing.record_events(events, self.model, agent=attempt.agent)
                # kagent leaves a task `working` when the agent ends without a final text; if it did tool work the
                # gate judges the evidence like any other run (a silent end is not a failed run)
                silent_end = attempt.a2a_state == "working" and any(e["type"] == "tool" for e in events)
                if attempt.a2a_state != "completed" and not silent_end:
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

    async def _resume(self, client: Any, a2a_task_id: str, context_id: str | None, approve: bool, reason: str | None,
                      on_progress: Any) -> dict[str, Any]:
        live = getattr(client, "resume_task_live", None)
        last: Exception | None = None
        for i in range(RESUME_ATTEMPTS):
            try:
                if live is not None and self.live_status:
                    return await live(a2a_task_id, context_id, approve, reason, on_progress)
                return await client.resume_task(a2a_task_id, context_id, approve, reason)
            except Exception as exc:
                if not is_transport_error(exc) or i == RESUME_ATTEMPTS - 1:
                    raise
                last = exc
                delay = (self.retry_backoff / 3) * (i + 1)
                log.warning("resume of A2A task %s failed (%s) — retry %d/%d in %.0fs", a2a_task_id, exc, i + 1, RESUME_ATTEMPTS - 1, delay)
                await self._sleep(delay)
        raise last or RuntimeError("unreachable")

    async def _handle_approvals(self, result: dict[str, Any], attempt: Attempt, step: PipelineStep, url: str, ctx: dict[str, Any],
                                task: Task | None, on_progress: Any) -> dict[str, Any] | None:
        """While the agent is paused on a gated tool call: answer it from the step's policy and resume, or — when a
        human must answer — persist the pause on the task and return None. A call the reviewer already rejected in
        this attempt is auto-rejected again (no ping-pong)."""
        for _ in range(MAX_PAUSES_PER_ATTEMPT):
            if not hitl.is_paused(result):
                return result
            requests = hitl.approval_requests(result)
            if not requests:  # input-required without a confirmation we understand → let the gate judge the run
                return result
            req = requests[0]
            digest = hitl.args_digest(req.args)
            verdict, why = ("auto", "unattended run") if task is not None and task.spec.unattended else policy.decide_tool(step, ctx, req)
            repeated = any(d.tool == req.name and d.args_digest == digest and d.decision == "reject" for d in attempt.approvals)
            if repeated:
                attempt.approvals.append(ToolDecision(tool=req.name, args_digest=digest, decision="reject", auto=True,
                                                      reason="the same call was already rejected by the reviewer"))
                if task is not None:
                    self._status(task, f"{attempt.agent} · {req.name} asked again after a rejection — rejected automatically")
                result = await self._resume(self.client_factory(url), result["id"], result.get("contextId"), False,
                                            "This exact call was already rejected by the reviewer. Do not ask again; finish with what you have.", on_progress)
                continue
            if verdict == "auto":
                attempt.approvals.append(ToolDecision(tool=req.name, args_digest=digest, decision="approve", auto=True, reason=why))
                if task is not None:
                    self._status(task, f"{attempt.agent} · {req.name} approved automatically ({why})")
                result = await self._resume(self.client_factory(url), result["id"], result.get("contextId"), True, None, on_progress)
                continue
            if task is None:
                return result
            events = history_to_events(result)
            task.pending = Pending(kind="tool", step=step.step, attempt_n=attempt.n, tool=req, a2a_task_id=result.get("id"),
                                   context_id=result.get("contextId"), writes_so_far=summarize(events)["writes"])
            task.state = TaskState.awaiting_approval
            attempt.a2a_task_id, attempt.a2a_state = result.get("id"), hitl.PAUSED_STATE
            attempt.summary = summarize(events) | {"seconds": attempt.summary.get("seconds", 0)}
            self._status(task, f"{attempt.agent} asks to {_tool_line({'name': req.name, 'args': req.args})} — your decision ({why})")
            await self._event("pause", task, attempt.agent, f"asks to {_tool_line({'name': req.name, 'args': req.args})} — {why}",
                              {"tool": req.name, "attempt_n": attempt.n, "kind": "tool"})
            return None
        raise RuntimeError(f"agent asked for approval more than {MAX_PAUSES_PER_ATTEMPT} times in one attempt")

    async def _send_with_retry(self, url: str, text: str, attempt: Attempt, on_progress: Any = None) -> dict[str, Any]:
        client = self.client_factory(url)
        last: Exception | None = None
        for i in range(self.retry_attempts):
            try:
                live = getattr(client, "send_task_live", None)
                if live is not None and self.live_status:
                    try:
                        result = await live(text, on_progress)
                    except Exception as exc:  # protocol trouble with the live path → plain blocking send
                        if is_rate_limited(str(exc)):
                            raise
                        log.warning("live A2A path failed (%s) — falling back to blocking send", exc)
                        result = await client.send_task(text)
                else:
                    result = await client.send_task(text)
            except Exception as exc:
                if not is_rate_limited(str(exc)) or i == self.retry_attempts - 1:
                    raise
                last = exc
            else:
                state = (result.get("status") or {}).get("state")
                out = final_text(result)
                did_work = any(e["type"] == "tool" for e in history_to_events(result))
                # rate-limited or kagent-`failed` runs are retried; a run kagent left `working` that did tool work but
                # ended without a final text is real (Gemini does that) — the gate decides, no re-run
                silent_end = state == "working" and did_work and not out.strip()
                paused = hitl.is_paused(result)  # waiting for a tool approval — never a failure, never re-sent
                glitch = state == "failed" and any(m in out for m in GLITCH_MARKERS)
                transient = state != "completed" and not silent_end and not paused and (is_rate_limited(out) or not out.strip() or glitch)
                if not transient or i == self.retry_attempts - 1:
                    return result
                last = RuntimeError(f"agent ended {state!r} ({'rate-limited' if is_rate_limited(out) else 'model glitch' if glitch else 'no output'}): {out[:120]}")
            attempt.retries += 1
            delay = self.retry_backoff * (i + 1)
            log.warning("rate limited (%s) — retry %d/%d in %.0fs", last, i + 1, self.retry_attempts - 1, delay)
            await self._sleep(delay)
        raise last or RuntimeError("unreachable")

    async def _save(self, task: Task) -> None:
        task.touch()
        await self.repo.save(task)
        self.hub.publish({"type": "task", "task": task.model_dump(mode="json")})
