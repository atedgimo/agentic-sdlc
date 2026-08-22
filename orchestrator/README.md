# orchestrator — holds task state, drives agents over A2A

The central, **deterministic** component of the ASDLC system (brief: "a central Orchestrator holds
state and invokes the relevant agent — agents don't call each other"). No LLM here: a FastAPI
service with an explicit task state machine, a declared agent graph, and a Langfuse trace per task.

```
POST /tasks {goal, project, agent} ─► queued ─► running ─► completed | failed
                                                  │  A2A message/send (blocking) to the agent from config/pipeline.yaml
                                                  ▼
                                   kagent controller ─► agent pod (Coder) ─► ToolServer / workspace
```

| Method | Path | |
|---|---|---|
| `POST` | `/tasks` | body `{"goal": "...", "project": "sample-project", "agent": "coder"}` → **202** `{id, state}`; the run is scheduled in-process |
| `GET` | `/tasks/{id}` | state, attempts (agent, times, A2A state, summary `{llm_turns, tool_calls, tools, usage, seconds}`, report, error, trace_url) |
| `GET` | `/tasks` | newest first |
| `GET` | `/agents` | the declared graph + live agent cards |
| `GET` | `/healthz` | `{status, version, tasks, state_path, tracing}` |
| `GET` | `/` | **built-in UI**: submit a goal, live task list, attempts/report/trace link (`static/index.html`, plain JS over this API) |
| `GET` | `/docs` | OpenAPI / Swagger UI |

## Layout

```
asdlc_orchestrator/
  models.py     TaskSpec / Attempt / Task / TaskState (pydantic)
  a2a.py        A2AClient (agent card, message/send) + history_to_events / summarize / final_text
  tracing.py    Langfuse v4 + httpx instrumentation (trace propagation); no-op without keys
  store.py      TaskRepository protocol; JsonFileRepository (in-memory + atomic JSON snapshot on /state)
  registry.py   pipeline.yaml loader (+ <AGENT>_A2A_URL env overrides)
  service.py    Orchestrator: create(), run_task() — the state machine
  app.py        FastAPI routes; __main__.py runs uvicorn on :8080
config/pipeline.yaml   the declared relationship graph for local runs (in-cluster: chart values.graph → ConfigMap)
chart/          Helm chart: Deployment, Service (+ NodePort 30084), PVC (kept on uninstall), ConfigMap from values.graph
tests/          offline: real A2A fixture + FakeA2A; `uv run pytest`
```

## Run

```
make orch-test                       # offline tests
make orch-build orch-load orch-deploy  # image → node → helm upgrade --install orchestrator/chart -n asdlc
make orch-lint / orch-template         # lint + render the chart offline
make orch-ui                           # http://<vm-ip>:30084/  (API docs at /docs)
make orch-task GOAL="..."            # POST + poll, prints report + trace URL
make orch-logs / orch-status / orch-url

# locally on the Mac against the cluster's controller (NodePort 30083):
cd orchestrator && CODER_A2A_URL=http://<vm-ip>:30083/api/a2a/kagent/coder/ STATE_PATH=/tmp/tasks.json \
  uv run python -m asdlc_orchestrator
```

Step 4 scope: one agent, one attempt per task, trust the agent's report. Step 5 adds the
Coder↔Testing loop, deterministic gates, escalation and Postgres behind `TaskRepository`.
