"""LLM-as-judge for the semantic checks — gemini on Vertex with the project's existing service-account key.
Rubrics are markdown files in experiments/rubrics/; the judge answers strict JSON {"score": 0..1, "reason": "..."}."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Protocol

from .datasets import Item
from .evaluators import Score

RUBRIC_DIR = Path(__file__).resolve().parent.parent / "rubrics"


class Judge(Protocol):
    async def score(self, item: Item, task: dict[str, Any]) -> Score: ...


def rubric(name: str) -> str:
    p = RUBRIC_DIR / f"{name}.md"
    if not p.exists():
        raise FileNotFoundError(f"no rubric {name!r} in {RUBRIC_DIR}")
    return p.read_text()


def judge_input(item: Item, task: dict[str, Any]) -> str:
    a = (task.get("attempts") or [{}])[-1] or {}
    parts = [f"## Item input\n{json.dumps(item.input, indent=1)[:6000]}"]
    if a.get("artifact"):
        parts.append(f"## Produced artifact\n{json.dumps(a['artifact'], indent=1)[:8000]}")
    if a.get("verdict"):
        parts.append(f"## Verdict\n{json.dumps(a['verdict'], indent=1)[:3000]}")
    if a.get("report"):
        parts.append(f"## Agent's final answer\n{a['report'][:4000]}")
    return "\n\n".join(parts)


class FakeJudge:
    """Deterministic stand-in for the demo target and the tests."""

    def __init__(self, value: float = 0.8) -> None:
        self.value = value
        self.calls: list[str] = []

    async def score(self, item: Item, task: dict[str, Any]) -> Score:
        self.calls.append(item.id)
        return Score(f"judge:{item.judge}", self.value, "fake judge", kind="judge")


class VertexJudge:
    def __init__(self, model: str | None = None) -> None:
        from google import genai  # lazy: only the cluster target needs it

        key = os.path.expanduser(os.environ.get("VERTEX_SA_KEY_FILE", "~/.config/asdlc/vertex-sa.json"))
        os.environ.setdefault("GOOGLE_APPLICATION_CREDENTIALS", key)
        self.model = model or os.environ.get("VERTEX_MODEL", "gemini-2.5-flash")
        project = next((os.environ[k] for k in ("VERTEX_PROJECT", "VERTEX_PROJECT_ID", "GOOGLE_CLOUD_PROJECT", "GCP_PROJECT") if os.environ.get(k)), None)
        if not project:
            raise RuntimeError("the judge needs the Vertex project id: set VERTEX_PROJECT_ID (or VERTEX_PROJECT) in .env")
        self.client = genai.Client(vertexai=True, project=project, location=os.environ.get("VERTEX_LOCATION", "us-central1"))

    async def score(self, item: Item, task: dict[str, Any]) -> Score:
        from google.genai import types

        prompt = (rubric(item.judge or "spec_intent") + "\n\n" + judge_input(item, task)
                  + '\n\nAnswer with exactly one JSON object: {"score": <number between 0 and 1>, "reason": "<one or two sentences>"}')
        config = types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0, max_output_tokens=2048,
                                             thinking_config=types.ThinkingConfig(thinking_budget=0))  # thoughts would eat the budget
        resp = await self.client.aio.models.generate_content(model=self.model, contents=prompt, config=config)
        parsed = parse_judge_answer(resp.text or "")
        if parsed is None:
            return Score(f"judge:{item.judge}", 0.0, f"judge answer unreadable: {(resp.text or '')[:120]!r}", kind="judge")
        value, reason = parsed
        return Score(f"judge:{item.judge}", value, reason, kind="judge")


def parse_judge_answer(text: str) -> tuple[float, str] | None:
    """{"score": 0..1, "reason": "..."} — tolerant of fences, prose around it, and a truncated reason."""
    import re

    m = re.search(r"\{.*\}", text, re.S) or re.search(r"\{.*", text, re.S)
    if not m:
        return None
    body = m.group(0)
    try:
        data = json.loads(body)
    except ValueError:
        score = re.search(r'"score"\s*:\s*([0-9.]+)', body)
        if not score:
            return None
        reason = re.search(r'"reason"\s*:\s*"([^"]*)', body)
        data = {"score": score.group(1), "reason": (reason.group(1) if reason else "") + " …"}
    try:
        value = max(0.0, min(1.0, float(data.get("score", 0.0))))
    except (TypeError, ValueError):
        return None
    return value, str(data.get("reason", ""))[:300]
