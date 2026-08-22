# orchestrator — holds task state, drives agents over A2A

The central, **deterministic** component of the ASDLC system (brief: "a central Orchestrator holds
state and invokes the relevant agent — agents don't call each other"). No LLM here: a FastAPI
service with an explicit task state machine, a declared agent graph, and a Langfuse trace per task.

```
POST /tasks {goal, project, max_loops?} ─► queued ─► [implement: coder] ─gate─► [verify: testing] ─gate─► completed
                                                          ▲                          │ gate failed → feedback
                                                          └── loops < max_loops ─────┘   loops exhausted → escalated
                                                A2A message/send (blocking) per step; agents from config/pipeline.yaml
```

| Method | Path | |
|---|---|---|
| `POST` | `/tasks` | body `{"goal": "...", "project": "sample-project", "max_loops": 3}` (optional `"agent"` = ad-hoc single run, no gate) → **202** `{id, state}` |
| `GET` | `/tasks/{id}` | state (`queued/running/completed/failed/escalated`), `loops/max_loops`, `escalation`, attempts (step, agent, gate `{name, passed, reasons, feedback}`, verdict, input_context, retries, summary, report, trace_url) |
| `GET` | `/tasks` | newest first |
| `GET` | `/agents` | the declared graph + live agent cards |
| `GET` | `/healthz` | `{status, version, tasks, state_path, tracing}` |
| `GET` | `/` | **built-in UI**: submit a goal, live task list, attempts/report/trace link (`static/index.html`, plain JS over this API) |
| `GET` | `/docs` | OpenAPI / Swagger UI |

## Layout

```
asdlc_orchestrator/
  models.py     TaskSpec / Attempt / GateResult / Task / TaskState (pydantic)
  a2a.py        A2AClient (agent card, message/send) + history_to_events (MCP results normalised) / summarize / final_text
  gates.py      deterministic gates from tool evidence: coder_evidence, testing_verdict, parse_verdict
  prompts.py    what each step's agent is told (implement / verify + feedback)
  tracing.py    Langfuse v4 + httpx instrumentation (trace propagation); no-op without keys
  store.py      async TaskRepository: JsonFileRepository (snapshot) · PostgresRepository (asyncpg, JSONB, one-time import)
  registry.py   pipeline.yaml loader: agents + steps with gate / on_fail / max_loops (+ <AGENT>_A2A_URL overrides)
  service.py    Orchestrator: create(), run_task() — the loop engine with 429 backoff and escalation
  app.py        FastAPI routes; __main__.py runs uvicorn on :8080
config/pipeline.yaml   the declared relationship graph for local runs (in-cluster: chart values.graph → ConfigMap)
chart/          Helm chart: Deployment (+ wait-for-db), Service (+ NodePort 30084), PVC, ConfigMap from values.graph,
                postgres subchart (groundhog2k) fed by Secret orchestrator-postgres
tests/          offline: real A2A fixture + FakeA2A; `uv run pytest`
```

## Run

```
make orch-test                       # offline tests (gates, loop, API)
make orch-test-db                    # Postgres repository tests in a throwaway container
make orch-build orch-load orch-deploy  # image → node → helm upgrade --install orchestrator/chart -n asdlc
make orch-lint / orch-template         # lint + render the chart offline
make orch-ui                           # http://<vm-ip>:30084/  (API docs at /docs)
make orch-task GOAL="..."            # POST + poll, prints report + trace URL
make orch-logs / orch-status / orch-url

# locally on the Mac against the cluster's controller (NodePort 30083):
cd orchestrator && CODER_A2A_URL=http://<vm-ip>:30083/api/a2a/kagent/coder/ STATE_PATH=/tmp/tasks.json \
  uv run python -m asdlc_orchestrator
```

Step 5 scope: Coder↔Testing loop with evidence gates, escalation to `escalated`, Postgres state. Next: the
Tech Lead / PDM / Architect hops with spec/ADR schemas (step 6), SSE live UI (7), HITL resume on `escalated` (8).
