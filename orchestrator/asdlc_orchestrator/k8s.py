"""Read-only view of the kagent objects behind the declared graph, from inside the cluster.

Uses the pod's ServiceAccount token against the Kubernetes API (no client library): Agents, ModelConfigs and
MCPServers in the agents' namespace plus the agent Deployments' readiness. The chart grants exactly that (Role +
RoleBinding in the kagent namespace). Outside a cluster — or without RBAC — `cluster_view()` returns None and the
Agents page shows the declared graph with "cluster view unavailable".
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

log = logging.getLogger(__name__)
SA_DIR = Path("/var/run/secrets/kubernetes.io/serviceaccount")
Fetch = Callable[[str], Awaitable[dict[str, Any] | None]]
HARNESS = "kagent runtime (ADK) — no external harness"


def in_cluster() -> bool:
    return bool(os.environ.get("KUBERNETES_SERVICE_HOST")) and (SA_DIR / "token").exists()


async def _fetch_factory() -> Fetch:
    token = (SA_DIR / "token").read_text().strip()
    host = os.environ.get("KUBERNETES_SERVICE_HOST", "kubernetes.default.svc")
    port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
    base = f"https://{host}:{port}"
    ca = str(SA_DIR / "ca.crt")
    client = httpx.AsyncClient(base_url=base, headers={"Authorization": f"Bearer {token}"}, verify=ca, timeout=10.0)

    async def fetch(path: str) -> dict[str, Any] | None:
        r = await client.get(path)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    return fetch


def _cond(obj: dict[str, Any], kind: str = "Ready") -> bool | None:
    for c in (obj.get("status") or {}).get("conditions") or []:
        if c.get("type") == kind:
            return c.get("status") == "True"
    return None


async def cluster_view(namespace: str | None = None, fetch: Fetch | None = None) -> dict[str, Any] | None:
    ns = namespace or os.environ.get("AGENTS_NAMESPACE", "kagent")
    if fetch is None:
        if not in_cluster():
            return None
        try:
            fetch = await _fetch_factory()
        except Exception as exc:
            log.warning("kubernetes client unavailable: %s", exc)
            return None
    try:
        agents = await fetch(f"/apis/kagent.dev/v1alpha2/namespaces/{ns}/agents") or {}
        models = await fetch(f"/apis/kagent.dev/v1alpha2/namespaces/{ns}/modelconfigs") or {}
        servers = await fetch(f"/apis/kagent.dev/v1alpha1/namespaces/{ns}/mcpservers") or {}
        deploys = await fetch(f"/apis/apps/v1/namespaces/{ns}/deployments") or {}
    except Exception as exc:
        log.warning("cluster view failed: %s", exc)
        return None
    model_by_name = {m["metadata"]["name"]: m for m in models.get("items") or []}
    deploy_by_name = {d["metadata"]["name"]: d for d in deploys.get("items") or []}
    out_agents = []
    for a in agents.get("items") or []:
        name = a["metadata"]["name"]
        decl = (a.get("spec") or {}).get("declarative") or {}
        mc = model_by_name.get(decl.get("modelConfig") or "")
        tools = []
        for t in decl.get("tools") or []:
            ms = t.get("mcpServer") or {}
            if not ms:
                continue
            approvals = set(ms.get("requireApproval") or [])
            for tn in ms.get("toolNames") or []:
                tools.append({"name": tn, "server": ms.get("name"), "require_approval": tn in approvals})
        dep = deploy_by_name.get(name) or {}
        st = dep.get("status") or {}
        out_agents.append({
            "name": name,
            "namespace": ns,
            "description": (a.get("spec") or {}).get("description"),
            "ready": _cond(a),
            "accepted": _cond(a, "Accepted"),
            "replicas": {"ready": int(st.get("readyReplicas") or 0), "wanted": int(st.get("replicas") or 0)},
            "model_config": None if not mc else {"name": mc["metadata"]["name"], "model": (mc.get("spec") or {}).get("model"),
                                                 "provider": (mc.get("spec") or {}).get("provider")},
            "tools": tools,
            "harness": HARNESS,
        })
    return {
        "namespace": ns,
        "agents": out_agents,
        "model_configs": [{"name": m["metadata"]["name"], "model": (m.get("spec") or {}).get("model"), "provider": (m.get("spec") or {}).get("provider")}
                          for m in models.get("items") or []],
        "mcp_servers": [{"name": s["metadata"]["name"], "ready": _cond(s, "Programmed") if _cond(s, "Programmed") is not None else _cond(s, "Ready"),
                         "transport": ((s.get("spec") or {}).get("transportType")), "image": ((s.get("spec") or {}).get("deployment") or {}).get("image")}
                        for s in servers.get("items") or []],
    }


def demo_cluster_view(agents: list[str]) -> dict[str, Any]:
    """What the cluster view looks like on the real cluster (for the demo backend and the browser tests)."""
    tools_by_agent = {
        "coder": ["list_files", "read_file", "write_file", "run_pytest", "git_commit"],
        "testing": ["list_files", "read_file", "run_pytest", "git_diff", "git_log"],
    }
    default_tools = ["list_files", "read_file", "write_file"]
    return {
        "namespace": "kagent",
        "agents": [{
            "name": a, "namespace": "kagent", "description": f"{a} agent (demo)", "ready": True, "accepted": True,
            "replicas": {"ready": 1, "wanted": 1},
            "model_config": {"name": "gemini-vertex", "model": "gemini-2.5-flash", "provider": "GeminiVertexAI"},
            "tools": [{"name": t, "server": "toolserver", "require_approval": a == "coder" and t == "git_commit"}
                      for t in tools_by_agent.get(a, default_tools)],
            "harness": HARNESS,
        } for a in agents],
        "model_configs": [{"name": "gemini-vertex", "model": "gemini-2.5-flash", "provider": "GeminiVertexAI"},
                          {"name": "gemini-flash-lite", "model": "gemini-3.5-flash-lite", "provider": "Gemini"}],
        "mcp_servers": [{"name": "toolserver", "ready": True, "transport": "http", "image": "asdlc/toolserver:dev"}],
    }
