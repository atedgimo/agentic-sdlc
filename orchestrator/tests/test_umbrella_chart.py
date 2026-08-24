"""Step 13: the umbrella chart (charts/asdlc) renders a whole environment per namespace — checked with `helm template`
on the host (skipped when helm is missing). Both env files must render, and the namespace-aware defaults must hold."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]  # the repo root
CHART = ROOT / "charts" / "asdlc"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed")


def _ensure_deps() -> None:
    """CI has no vendored .tgz (orchestrator/chart/charts/*.tgz is gitignored) — fetch them, innermost chart first."""
    for chart in (ROOT / "orchestrator" / "chart", CHART):
        charts_dir = chart / "charts"
        if not charts_dir.exists() or not list(charts_dir.glob("*.tgz")):
            subprocess.run(["helm", "dependency", "update", str(chart)], check=True, capture_output=True)


def render(env: str, namespace: str, extra: list[str] | None = None) -> list[dict]:
    _ensure_deps()
    out = subprocess.run(["helm", "template", "asdlc-test", str(CHART), "-n", namespace, "-f", str(ROOT / "envs" / f"{env}.yaml"), *(extra or [])],
                         check=True, capture_output=True, text=True).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def by_kind(docs: list[dict], kind: str) -> dict[str, dict]:
    return {d["metadata"]["name"]: d for d in docs if d.get("kind") == kind}


def test_staging_renders_a_whole_namespaced_environment():
    docs = render("staging", "asdlc-staging", ["--set", "global.imageTag=sha-abc1234"])
    agents = by_kind(docs, "Agent")
    assert sorted(agents) == ["architect", "coder", "pdm", "techlead", "testing"]
    coder = agents["coder"]["spec"]["declarative"]
    assert coder["tools"][0]["mcpServer"]["requireApproval"] == ["git_commit"]
    assert "You are the Coder agent" in coder["systemMessage"] and coder["modelConfig"] == "gemini-vertex"
    env = {e["name"]: e.get("value") for e in coder["deployment"]["env"]}
    assert env["OTEL_RESOURCE_ATTRIBUTES"] == "langfuse.environment=staging" and env["OTEL_TRACING_ENABLED"] == "true"
    assert "OTEL_TRACING_ENABLED" not in {e["name"] for e in agents["pdm"]["spec"]["declarative"]["deployment"]["env"]}
    # the graph points at this namespace; the workspace and the board too
    cm = by_kind(docs, "ConfigMap")["orchestrator-pipeline"]
    graph = yaml.safe_load(cm["data"]["pipeline.yaml"])
    assert graph["agents"]["coder"]["a2a_url"].endswith("/api/a2a/asdlc-staging/coder/")
    assert {s["step"] for s in graph["pipelines"]["feature"]} == {"spec", "design", "plan", "implement", "verify"}
    orch = by_kind(docs, "Deployment")["orchestrator"]
    oenv = {e["name"]: e.get("value") for e in orch["spec"]["template"]["spec"]["containers"][0]["env"] if "value" in e}
    assert oenv["WORKSPACE_API_URL"] == "http://toolserver.asdlc-staging.svc.cluster.local:3000"
    assert oenv["AGENTS_NAMESPACE"] == "asdlc-staging" and oenv["LANGFUSE_TRACING_ENVIRONMENT"] == "staging"
    # global.imageTag wins everywhere
    assert orch["spec"]["template"]["spec"]["containers"][0]["image"] == "asdlc/orchestrator:sha-abc1234"
    assert by_kind(docs, "MCPServer")["toolserver"]["spec"]["deployment"]["image"] == "asdlc/toolserver:sha-abc1234"
    assert by_kind(docs, "Deployment")["board"]["spec"]["template"]["spec"]["containers"][0]["image"] == "asdlc/ui:sha-abc1234"
    # ports
    services = by_kind(docs, "Service")
    assert services["orchestrator-nodeport"]["spec"]["ports"][0]["nodePort"] == 31084
    assert services["board"]["spec"]["ports"][0]["nodePort"] == 31086


def test_prod_keeps_default_environment_stable_names_and_the_kept_pvc_wiring():
    docs = render("prod", "asdlc")
    orch = by_kind(docs, "Deployment")["orchestrator"]
    names = {e["name"] for e in orch["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert "LANGFUSE_TRACING_ENVIRONMENT" not in names  # prod = Langfuse "default" → history continuous
    coder_env = {e["name"] for e in by_kind(docs, "Agent")["coder"]["spec"]["declarative"]["deployment"]["env"]}
    assert "OTEL_RESOURCE_ATTRIBUTES" not in coder_env
    assert by_kind(docs, "StatefulSet")["orchestrator-postgres"]  # fullnameOverride → the old PVC re-attaches
    oenv = {e["name"]: e.get("value") for e in orch["spec"]["template"]["spec"]["containers"][0]["env"] if "value" in e}
    assert oenv["PGHOST"] == "orchestrator-postgres"
    services = by_kind(docs, "Service")
    assert services["orchestrator-nodeport"]["spec"]["ports"][0]["nodePort"] == 30084 and services["board"]["spec"]["ports"][0]["nodePort"] == 30086
    # the RBAC reads the release namespace (helm template without --namespace flag context still fills metadata)
    role = by_kind(docs, "Role")
    assert role and list(role.values())[0]["metadata"]["namespace"] == "asdlc"


def test_standalone_orchestrator_chart_is_unchanged_for_the_legacy_release():
    _ensure_deps()
    out = subprocess.run(["helm", "template", "orchestrator", str(ROOT / "orchestrator" / "chart"), "-n", "asdlc"],
                         check=True, capture_output=True, text=True).stdout
    docs = [d for d in yaml.safe_load_all(out) if d]
    cm = by_kind(docs, "ConfigMap")["orchestrator-pipeline"]
    graph = yaml.safe_load(cm["data"]["pipeline.yaml"])
    assert graph["agents"]["coder"]["a2a_url"] == "http://kagent-controller.kagent.svc.cluster.local:8083/api/a2a/kagent/coder/"
    orch = by_kind(docs, "Deployment")["orchestrator"]
    oenv = {e["name"]: e.get("value") for e in orch["spec"]["template"]["spec"]["containers"][0]["env"] if "value" in e}
    assert oenv["AGENTS_NAMESPACE"] == "kagent" and oenv["WORKSPACE_API_URL"] == "http://toolserver.kagent.svc.cluster.local:3000"
