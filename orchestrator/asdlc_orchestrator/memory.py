"""Local project memory (step 11): notes per target repository, written by the orchestrator from what actually
happened, injected into every agent prompt as "Project notes". kagent's Memory CRD only speaks Pinecone, so this
lives in our own store (table `project_memory`) — visible and editable on the Agents page, off for evaluation runs.

Writers are deterministic (no LLM summarisation):
    reviewer    a human's "changes" / "retry" note on a step          "implement: keep sqrt in calc.py, no new module"
    pitfall     a gate failure that the next attempt of the same step fixed   "implement: files outside the task's allowed scope …"
    convention  an accepted ADR's decision and the files it touches    "ADR Add power and sqrt: use the math module … — files: calc.py, …"
    history     a completed feature: the interfaces that landed        "Add power and sqrt: power(base, exponent), sqrt(x) in calc.py"
    manual      typed on the Agents page
Notes are de-duplicated by text, capped per project (MAX_ACTIVE), and the newest INJECT go into the prompts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from .models import utcnow

MAX_ACTIVE = 50
INJECT = 10
MAX_NOTE = 300
KINDS = ("reviewer", "pitfall", "convention", "history", "manual")
Kind = Literal["reviewer", "pitfall", "convention", "history", "manual"]


class ProjectNote(BaseModel):
    id: int | None = None
    project: str
    kind: Kind = "manual"
    note: str = Field(min_length=1, max_length=MAX_NOTE)
    source_task: str | None = None
    source_step: str | None = None
    at: datetime = Field(default_factory=utcnow)
    active: bool = True


def clip(text: str, n: int = MAX_NOTE) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def notes_block(notes: list[ProjectNote]) -> str:
    """The prompt section; empty string when there is nothing to say."""
    if not notes:
        return ""
    lines = "\n".join(f"- [{n.kind}] {n.note}" for n in notes[:INJECT])
    return ("\n\nProject notes (learned on this repository earlier — follow them unless the task says otherwise):\n" + lines)


def adr_note(adr: dict[str, Any]) -> str | None:
    decision = str(adr.get("decision") or "").strip()
    if not decision:
        return None
    files = ", ".join(str(f) for f in (adr.get("files_touched") or [])[:6])
    title = str(adr.get("title") or "ADR").strip()
    return clip(f"ADR {title}: {decision}" + (f" — files: {files}" if files else ""))


def history_note(spec: dict[str, Any] | None, adr: dict[str, Any] | None, goal: str | None, files: list[str] | None = None) -> str | None:
    """What a finished task left behind: the spec's title (or the goal, shortened), the ADR's interfaces, the files."""
    title = str((spec or {}).get("title") or "").strip() or clip(str(goal or "").split(". ")[0].split("\n")[0], 100).rstrip(".")
    if not title:
        return None
    ifaces = [str(i.get("signature") or i.get("name") or "") for i in ((adr or {}).get("interfaces") or [])[:5]]
    ifaces = [i for i in ifaces if i]
    touched = [str(f) for f in ((adr or {}).get("files_touched") or files or [])[:4]]
    body = f"{title}: " + (", ".join(ifaces) if ifaces else "done") + (f" in {', '.join(touched)}" if touched else "")
    return clip(body)
