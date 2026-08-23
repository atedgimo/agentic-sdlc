"""The runner end to end against the in-process demo backend: every family, the fake judge, a report with thresholds."""

from __future__ import annotations

import httpx

from asdlc_orchestrator.demo import build_demo_app
from eval.datasets import load_all
from eval.harness import Orchestrator
from eval.judge import FakeJudge
from eval.report import aggregate
from eval.run import run_item, score_all


async def test_runner_scores_one_item_per_family_on_the_demo(tmp_path, monkeypatch):
    app = build_demo_app(delay=0, testing_fail_first=False, tool_approval=True)
    async with app.router.lifespan_context(app):
        orch = Orchestrator("http://demo", transport=httpx.ASGITransport(app=app))
        judge = FakeJudge(0.9)
        items = []
        for fam in ("pdm", "architect", "techlead", "coder", "testing", "e2e"):
            items.append(next(i for i in load_all([fam])))
        results = [await run_item(orch, it, "test-run", 60.0) for it in items]
        await score_all(orch, judge, {f"{i.family}/{i.id}": i for i in items}, results, 2)
        await orch.close()
    errors = [r for r in results if r.get("error")]
    assert not errors, errors
    by = {r["family"]: r for r in results}
    assert by["pdm"]["state"] == "completed" and any(s["name"] == "gate_as_expected" and s["value"] == 1 for s in by["pdm"]["scores"])
    assert any(s["name"].startswith("judge:") for s in by["pdm"]["scores"]) and judge.calls
    assert by["coder"]["state"] == "completed" and any(s["name"] == "pytest_pass" for s in by["coder"]["scores"])
    assert by["e2e"]["state"] == "completed" and any(s["name"] == "attempts_max" for s in by["e2e"]["scores"])
    assert by["testing"]["branch"].startswith("asdlc/")  # step 11: every item ran on its own clone (the demo's fake workspace)
    assert any(s["name"] == "rollback_on_reject" for s in by["e2e"]["scores"])
    summary = aggregate(results)
    assert set(summary) == {"pdm", "architect", "techlead", "coder", "testing", "e2e"} and all(v["errors"] == 0 for v in summary.values())
