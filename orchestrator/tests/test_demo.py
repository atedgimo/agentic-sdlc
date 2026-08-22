"""The demo backend runs the real engine end to end on canned agents (this is what the browser tests run against)."""

from __future__ import annotations

import asyncio

import httpx

from asdlc_orchestrator.demo import build_demo_app


async def test_demo_feature_runs_to_completion_with_one_loop(monkeypatch):
    monkeypatch.delenv("DEMO_COST", raising=False)
    app = build_demo_app(delay=0, testing_fail_first=True, tool_approval=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.get("/config")).json()["langfuse_public_url"].startswith("http")
            assert (await c.get("/cost")).json()["source"] == "demo"
            r = await c.post("/features?auto_approve=true", json={"title": "Add power and sqrt", "description": "power() and sqrt()"})
            tid = r.json()["id"]
            for _ in range(400):
                await asyncio.sleep(0.01)
                task = (await c.get(f"/tasks/{tid}")).json()
                if task["state"] not in ("queued", "running"):
                    break
            assert task["state"] == "completed", task.get("escalation") or task["attempts"][-1]
            steps = [a["step"] for a in task["attempts"]]
            assert steps[:3] == ["spec", "design", "plan"]
            verdicts = [(a.get("verdict") or {}).get("verdict") for a in task["attempts"] if a["step"] == "verify"]
            assert "fail" in verdicts and verdicts[-1] == "pass"  # the first verify failed once → the holding pattern
            assert task["artifacts"]["plan"]["tasks"][1]["id"] == "T2"
            kinds = {e["type"] for e in app.state.orchestrator.hub.replay(0)}
            assert kinds == {"task", "status", "event"}
