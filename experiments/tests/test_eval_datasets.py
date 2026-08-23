"""Datasets: every family loads, ids are unique, unknown keys are rejected, the Langfuse sync upserts by id."""

from __future__ import annotations

import pytest

from eval.datasets import FAMILIES, Item, load, load_all, sync


def test_all_families_load_and_have_regression_items():
    items = load_all()
    assert {i.family for i in items} == set(FAMILIES)
    assert len(items) >= 40 and len({(i.family, i.id) for i in items}) == len(items)
    assert sum(1 for i in items if "regression" in i.tags) >= 5
    assert all(i.setup for i in items if i.family in ("coder", "testing", "e2e"))
    assert all(i.judge for i in items if i.family in ("pdm", "architect", "techlead"))


def test_validation_rejects_bad_items(tmp_path):
    bad = tmp_path / "pdm.yaml"
    bad.write_text("- id: a\n  input: {}\n  expected: {}\n  bogus: 1\n")
    with pytest.raises(ValueError, match="unknown keys"):
        load("pdm", bad)
    bad.write_text("- id: a\n  input: {}\n  expected: {}\n- id: a\n  input: {}\n  expected: {}\n")
    with pytest.raises(ValueError, match="duplicate id"):
        load("pdm", bad)
    bad.write_text("- id: a\n  input: {}\n")
    with pytest.raises(ValueError, match="missing 'expected'"):
        load("pdm", bad)


class FakeLangfuse:
    def __init__(self) -> None:
        self.datasets: list[str] = []
        self.items: dict[str, dict] = {}

    def create_dataset(self, *, name, description=None, metadata=None):
        self.datasets.append(name)

    def create_dataset_item(self, *, dataset_name, id, input, expected_output, metadata):
        self.items[id] = {"dataset": dataset_name, "input": input, "expected": expected_output, "metadata": metadata}


def test_sync_creates_datasets_and_upserts_items():
    lf = FakeLangfuse()
    items = [Item(id="x", family="pdm", input={"title": "t"}, expected={"criteria_min": 1}, judge="spec_intent", tags=["regression"]),
             Item(id="y", family="coder", input={}, expected={}, setup={"reset": True, "files": {"a": "b"}})]
    counts = sync(lf, items)
    assert counts == {"asdlc/coder": 1, "asdlc/pdm": 1} and set(lf.datasets) == {"asdlc/pdm", "asdlc/coder"}
    assert lf.items["pdm:x"]["metadata"]["tags"] == ["regression"] and '"reset": true' in lf.items["coder:y"]["metadata"]["setup"]
    sync(lf, items)  # idempotent: same ids, same count
    assert len(lf.items) == 2
