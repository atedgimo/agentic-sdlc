"""Step 14 (architecture review): a cancel decided mid-attempt sticks, restarts recover queued tasks and reconcile the
accepted head from the clone, and gc removes orphaned clones."""

from __future__ import annotations

import asyncio
import time

from asdlc_orchestrator.models import TaskSpec, TaskState
from asdlc_orchestrator.service import Orchestrator
from asdlc_orchestrator.store import MemoryRepository
from asdlc_orchestrator.workspace import FakeWorkspace
from tests.conftest import make_pipeline
from tests.fakes import FakeRouter, coder_result, testing_result


class GatedClient:
    """A Coder that waits until the test releases it — the window in which the reviewer cancels."""

    def __init__(self, router: FakeRouter, gate: asyncio.Event) -> None:
        self.router, self.gate = router, gate

    def client(self, url: str):
        agent = url.rstrip("/").rsplit("/", 1)[-1]
        if agent != "coder":
            return self.router.client(url)
        outer = self

        class _C:
            async def send_task(self, text: str, blocking: bool = True):
                await outer.gate.wait()
                return coder_result()

        return _C()


async def test_cancel_during_a_running_attempt_is_not_overwritten_by_its_result():
    gate = asyncio.Event()
    router = FakeRouter(testing=[testing_result()])
    holder = GatedClient(router, gate)
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False), client_factory=holder.client,
                        retry_backoff=0.0, workspace=FakeWorkspace())
    task = await orch.create(TaskSpec(goal="g"))
    run = asyncio.create_task(orch.run_task(task.id))
    for _ in range(100):  # until the attempt exists and is in flight
        await asyncio.sleep(0.01)
        t = await orch.repo.get(task.id)
        if t.attempts and t.attempts[0].finished_at is None:
            break
    await orch.decide(task.id, "cancel", "changed my mind")
    gate.set()  # the Coder now "finishes" — its result must be dropped
    await run
    final = await orch.repo.get(task.id)
    assert final.state is TaskState.cancelled
    assert final.attempts[0].state is TaskState.cancelled and "cancelled while this attempt" in final.attempts[0].error
    assert all(a.step != "verify" for a in final.attempts)  # the pipeline never moved on


async def test_recover_rekicks_queued_tasks_and_adopts_the_clone_head():
    ws = FakeWorkspace()
    router = FakeRouter(coder=[coder_result()], testing=[testing_result()])
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False), client_factory=router.client,
                        retry_backoff=0.0, workspace=ws)
    queued = await orch.create(TaskSpec(goal="never started"))  # crash before run_task was scheduled
    running = await orch.create(TaskSpec(goal="mid-flight"))
    running.state = TaskState.running
    # simulate the crash window: the workspace accepted (new head) but the task record was never saved
    ws.heads[running.id] = "feedbeef" + "0" * 32
    await orch.repo.save(running)
    ids = await orch.recover()
    assert set(ids) == {queued.id, running.id}
    assert (await orch.repo.get(running.id)).workspace_head == "feedbeef" + "0" * 32
    ev = [e for e in await orch.repo.list_events(kinds=["workspace"]) if e.data.get("op") == "recover-head"]
    assert len(ev) == 1 and "recovered the accepted head" in ev[0].text


async def test_gc_removes_orphaned_clones_with_no_task_record():
    ws = FakeWorkspace()
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=False), client_factory=FakeRouter().client,
                        retry_backoff=0.0, workspace=ws)
    await ws.create("orphan1")  # a clone whose task save never happened
    ws.modified["orphan1"] = time.time() - 48 * 3600
    await ws.create("orphan-fresh")  # too new to collect
    out = await orch.gc_workspaces(24)
    assert out["removed"] == ["orphan1"] and "orphan-fresh" not in ws.removed
    ev = [e for e in await orch.repo.list_events(kinds=["workspace"]) if e.data.get("op") == "remove-orphan"]
    assert len(ev) == 1
