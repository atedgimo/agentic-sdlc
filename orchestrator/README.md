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
| `POST` | `/tasks` | `{goal | request, project?, pipeline?, agent?, max_loops?, auto_approve?}` → **202** `{id, state, pipeline}` |
| `POST` | `/features` · `/features/markdown` | a FeatureRequest (JSON, or markdown with front-matter) → a `feature` task (202) |
| `POST` | `/tasks/{id}/decision` | `{decision: approve|changes|cancel|retry, comment?}` — the human side of HITL (409 on invalid transitions) |
| `GET` | `/tasks/{id}` | state (`queued/running/completed/failed/escalated`), `loops/max_loops`, `escalation`, attempts (step, agent, gate `{name, passed, reasons, feedback}`, verdict, input_context, retries, summary, report, trace_url) |
| `GET` | `/tasks?state=` | newest first, optional state filter (e.g. `awaiting_approval`) |
| `GET` | `/agents` | the declared graph + live agent cards |
| `GET` | `/healthz` | `{status, version, tasks, state_path, tracing}` |
| `GET` | `/` | **built-in UI**: submit a goal, live task list, attempts/report/trace link (`static/index.html`, plain JS over this API) |
| `GET` | `/docs` | OpenAPI / Swagger UI |

## Layout

```
asdlc_orchestrator/
  models.py     FeatureRequest / TaskSpec / Attempt / GateResult / Cursor / Pending / Decision / Artifacts / Task / TaskState
  schemas.py    the contracts between agents: Spec, ADR, Plan (+ schema text for prompts)
  markdown.py   requests/*.md (front-matter + body) → FeatureRequest
  a2a.py        A2AClient (agent card, message/send) + history_to_events (MCP results normalised) / summarize / final_text
  gates.py      deterministic gates from tool evidence: coder_evidence, coder_scope, testing_verdict, spec/adr/plan_schema
  prompts.py    what each step's agent is told (implement / verify + feedback)
  tracing.py    Langfuse v4 + httpx instrumentation (trace propagation); no-op without keys
  store.py      async TaskRepository: JsonFileRepository (snapshot) · PostgresRepository (asyncpg, JSONB, one-time import)
  registry.py   pipeline.yaml loader: agents + steps with gate / on_fail / max_loops (+ <AGENT>_A2A_URL overrides)
  service.py    Orchestrator: advance() (one attempt, pausable), run_task(), decide(), recover() — loops, work items, HITL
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

Step 6 scope: the five-agent feature pipeline (PDM → Architect → Tech Lead → Coder ↔ Testing per work item), schema gates,
human approval at every hand-off, feature requests from files/UI/API, Gemini on Vertex AI. Next: SSE live UI (7), CI/CD (9).
