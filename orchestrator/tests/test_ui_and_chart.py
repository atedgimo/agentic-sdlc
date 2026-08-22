"""The built-in UI is served, and the Helm chart's agent graph matches config/pipeline.yaml."""

from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from asdlc_orchestrator.app import create_app
from tests.conftest import FakeA2A

ROOT = Path(__file__).resolve().parents[1]


def test_ui_is_served(make_orchestrator, a2a_result):
    with TestClient(create_app(make_orchestrator(FakeA2A(result=a2a_result)))) as client:
        r = client.get("/")
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert "ASDLC Orchestrator" in r.text and "/tasks" in r.text


def test_chart_graph_matches_local_pipeline_config():
    """chart/values.yaml is the in-cluster truth, config/pipeline.yaml the local default — keep them identical."""
    local = yaml.safe_load((ROOT / "config" / "pipeline.yaml").read_text())
    values = yaml.safe_load((ROOT / "chart" / "values.yaml").read_text())
    assert values["graph"] == local
