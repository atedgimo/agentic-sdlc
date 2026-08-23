"""Datasets are YAML files in experiments/datasets/ (the source of truth) and are mirrored into Langfuse datasets
(`asdlc/<family>`) so items, traces and scores can be browsed there."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

FAMILIES = ("pdm", "architect", "techlead", "coder", "testing", "e2e")
DATASET_DIR = Path(__file__).resolve().parent.parent / "datasets"
ALLOWED_KEYS = {"id", "input", "expected", "judge", "setup", "tags", "notes"}


@dataclass
class Item:
    id: str
    family: str
    input: dict[str, Any]
    expected: dict[str, Any]
    judge: str | None = None
    setup: dict[str, Any] | None = None  # {"reset": true, "files": {path: content}} — the project state the item needs
    tags: list[str] = field(default_factory=list)
    notes: str | None = None

    @property
    def dataset(self) -> str:
        return dataset_name(self.family)


def dataset_name(family: str) -> str:
    return f"asdlc/{family}"


def load(family: str, path: Path | None = None) -> list[Item]:
    if family not in FAMILIES:
        raise ValueError(f"unknown family {family!r} (known: {FAMILIES})")
    raw = yaml.safe_load((path or DATASET_DIR / f"{family}.yaml").read_text()) or []
    if not isinstance(raw, list):
        raise ValueError(f"{family}.yaml must be a list of items")
    items: list[Item] = []
    seen: set[str] = set()
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ValueError(f"{family}.yaml item #{i} is not a mapping")
        extra = set(entry) - ALLOWED_KEYS
        if extra:
            raise ValueError(f"{family}.yaml item #{i} has unknown keys: {sorted(extra)}")
        for key in ("id", "input", "expected"):
            if key not in entry:
                raise ValueError(f"{family}.yaml item #{i} is missing {key!r}")
        if entry["id"] in seen:
            raise ValueError(f"{family}.yaml: duplicate id {entry['id']!r}")
        seen.add(entry["id"])
        items.append(Item(id=str(entry["id"]), family=family, input=dict(entry["input"]), expected=dict(entry["expected"]),
                          judge=entry.get("judge"), setup=entry.get("setup"), tags=list(entry.get("tags") or []), notes=entry.get("notes")))
    return items


def load_all(families: list[str] | None = None) -> list[Item]:
    out: list[Item] = []
    for f in families or FAMILIES:
        out.extend(load(f))
    return out


def sync(langfuse: Any, items: list[Item]) -> dict[str, int]:
    """Create-or-update the Langfuse datasets and items (item ids are stable → upserts). Returns counts per dataset."""
    counts: dict[str, int] = {}
    for family in sorted({i.family for i in items}):
        name = dataset_name(family)
        langfuse.create_dataset(name=name, description=f"ASDLC evaluation — {family} family (source: experiments/datasets/{family}.yaml)",
                                metadata={"family": family})
        counts[name] = 0
    for it in items:
        langfuse.create_dataset_item(dataset_name=it.dataset, id=f"{it.family}:{it.id}", input=it.input, expected_output=it.expected,
                                     metadata={"family": it.family, "item": it.id, "tags": it.tags, "judge": it.judge,
                                               "setup": json.dumps(it.setup) if it.setup else None, "notes": it.notes})
        counts[it.dataset] += 1
    return counts
