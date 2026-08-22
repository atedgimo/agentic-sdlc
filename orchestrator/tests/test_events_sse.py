"""Event hub, SSE framing and the /events endpoint (snapshot + Last-Event-ID replay)."""

from __future__ import annotations

import asyncio
import json

import httpx

from asdlc_orchestrator.app import create_app
from asdlc_orchestrator.events import EventHub, sse
from asdlc_orchestrator.service import Orchestrator
from asdlc_orchestrator.store import MemoryRepository
from tests.conftest import make_pipeline
from tests.fakes import FakeRouter, artifact_result


def test_hub_publish_subscribe_replay():
    hub = EventHub(buffer=3)
    q = hub.subscribe()
    for i in range(5):
        hub.publish({"type": "status", "text": str(i)})
    assert hub.latest_id == 5
    assert q.qsize() == 5
    assert [e["text"] for e in hub.replay(2)] == ["2", "3", "4"]  # ring buffer keeps the last 3 (ids 3..5)
    assert hub.replay(5) == []
    hub.unsubscribe(q)
    assert hub.subscribers == 0


def test_hub_drops_a_stalled_subscriber():
    hub = EventHub(queue_size=1)
    q = hub.subscribe()
    hub.publish({"type": "status"})
    hub.publish({"type": "status"})  # queue full → subscriber dropped, engine never blocks
    assert hub.subscribers == 0 and q.qsize() == 1


def test_sse_frame():
    assert sse("status", '{"a": 1}', 7) == 'id: 7\nevent: status\ndata: {"a": 1}\n\n'
    assert sse("x", "l1\nl2") == "event: x\ndata: l1\ndata: l2\n\n"


def parse_frames(body: str) -> list[dict]:
    out = []
    for frame in body.split("\n\n"):
        if not frame.strip() or frame.startswith(":") or frame.startswith("retry:"):
            continue
        rec: dict = {}
        for line in frame.splitlines():
            k, _, v = line.partition(": ")
            rec.setdefault(k, []).append(v)
        out.append({"id": int(rec["id"][0]) if "id" in rec else None, "event": rec["event"][0], "data": json.loads("\n".join(rec["data"]))})
    return out


async def test_events_snapshot_and_replay(monkeypatch):
    monkeypatch.setenv("SSE_DROP_EVERY", "3")  # the stream closes itself after 3 events (else the test client would wait forever)
    router = FakeRouter(pdm=[artifact_result("spec")])
    orch = Orchestrator(MemoryRepository(), make_pipeline(approval=True), client_factory=router.client, retry_backoff=0.0)
    app = create_app(orch)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/features", json={"title": "Power", "description": "add power()"})
            assert r.status_code == 202
            tid = r.json()["id"]
            for _ in range(100):
                await asyncio.sleep(0.01)
                if (await c.get(f"/tasks/{tid}")).json()["state"] == "awaiting_approval":
                    break
            assert orch.hub.latest_id >= 3
            statuses = [e["text"] for e in orch.hub.replay(0) if e["type"] == "status"]
            assert any("pdm · drafting the spec" in s for s in statuses)
            assert any("waiting for your decision after spec" in s for s in statuses)

            r = await c.get("/events", headers={"Last-Event-ID": "0"})
            assert r.headers["content-type"].startswith("text/event-stream")
            assert r.headers["x-accel-buffering"] == "no"
            frames = parse_frames(r.text)
            assert frames[0]["event"] == "snapshot"
            assert [t["id"] for t in frames[0]["data"]["tasks"]] == [tid]
            assert frames[0]["id"] == orch.hub.latest_id
            assert [f["id"] for f in frames[1:]] == [1, 2, 3]
            assert {f["event"] for f in frames[1:]} <= {"task", "status", "event"}
            assert all(f["data"]["task"]["id"] == tid for f in frames[1:] if f["event"] == "task")

            # a client that missed the last 3 events gets exactly those (and the stream closes: drop reached)
            latest = orch.hub.latest_id
            r = await c.get("/events", headers={"Last-Event-ID": str(latest - 3)})
            frames = parse_frames(r.text)
            assert [f["id"] for f in frames[1:]] == [latest - 2, latest - 1, latest]

            r = await c.get(f"/events?lastEventId={latest - 3}")  # query fallback for clients that cannot set the header
            assert parse_frames(r.text)[1]["id"] == latest - 2
