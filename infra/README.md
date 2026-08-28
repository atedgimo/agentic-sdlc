# ASDLC infrastructure — steps 1–6

Local Kubernetes for the agentic-SDLC project: a Multipass VM running **k3s + Cilium**, with
**kagent** installed via Helm, one `ModelConfig` and one smoke-test `Agent`.
Everything is driven by the root [`Makefile`](../Makefile) — run `make help`.

```
┌─ macOS host (thin clients only) ───────────────────────────────────────┐
│  make · multipass · kubectl · helm · jq · kagent CLI                  │
│  ~/.kube/config  ──context "asdlc"──┐                                  │
└─────────────────────────────────────┼──────────────────────────────────┘
                                      ▼   https://<vm-ip>:6443
┌─ Multipass VM "asdlc" (Ubuntu 24.04, 4 CPU / 12 GiB / 40 GiB) ──────────┐
│  k3s (server)  ─ CNI: Cilium (eBPF)  ─ traefik · coredns · metrics     │
│  namespace kagent:  controller · ui · kmcp                              │
│     Secret kagent-gemini  ◄── ModelConfig gemini-flash ◄── Agent hello │
└────────────────────────────────────────────────────────────────────────┘
```

Everything stateful (cluster, pods, Secrets) lives **inside the VM**. The host only gets
CLIs and one kubeconfig context.

## Prerequisites (host)

| Tool | Install | Notes |
|---|---|---|
| Multipass | `brew install --cask multipass` | VM manager (QEMU on Apple Silicon) |
| kubectl, helm, jq | `brew install kubectl helm jq` | thin clients |
| kagent CLI | `make kagent-cli` | `brew install kagent` |
| GNU make | built-in (3.81 is fine) | |
| Google AI Studio key | <https://aistudio.google.com/apikey> | free tier; goes in `.env` |

Host sizing: the VM takes up to 12 GiB RAM while running (k3s+Cilium+kagent idle ≈ 3 GiB).
If you also run OrbStack/Docker Desktop Kubernetes, stop it first.

## Quick start

```bash
cp .env.example .env          # fill GOOGLE_API_KEY (and optionally OPENROUTER_API_KEY)
make up                       # step 1: ≈ 5–10 min on first run (image pulls)
make coder-up                 # step 2: ToolServer (kmcp) + Coder agent + one coding task
make langfuse-up              # step 3: self-hosted Langfuse + OTel wiring + one traced task
make orch-up                  # steps 4–5: orchestrator + Postgres + Testing agent + one task through the loop
make vertex-setup CONFIRM=yes vertex-secret vertex-probe agents-apply   # step 6: Vertex + all agents
make feature FILE=requests/add-power-and-sqrt.md                        # step 6: a feature through 5 agents with approvals
```

`make up` runs, in order — each target is idempotent and can be run alone:

| Target | What it does |
|---|---|
| `check-tools` | verifies host CLIs + `.env` keys (warns, doesn't fail, on missing keys) |
| `vm-create` | `multipass launch 24.04 --cpus 4 --memory 12G --disk 40G`; starts the VM if it exists |
| `k3s-install` | k3s with `--flannel-backend=none --disable-network-policy --disable-kube-proxy`, Cilium CLI, `cilium install 1.20.1` (kube-proxy replacement), waits for node Ready |
| `kubeconfig` | copies the VM kubeconfig, rewrites IP + names → context `asdlc`, backs up and merges `~/.kube/config` |
| `kagent-cli` | `brew install kagent` |
| `kagent-install` | namespace, Secrets from `.env`, `helm upgrade --install` `kagent-crds` + `kagent` with [`kagent/values.yaml`](kagent/values.yaml) |
| `apply` | `kubectl apply -f infra/k8s-manifests/` → `ModelConfig gemini-flash`, `Agent hello`, UI NodePort |
| `smoke-test` | `kagent invoke --agent hello` — **step 1 is done when this prints an answer** |

Daily use: `make down` (stop VM, keep state) · `make vm-create` (resume) · `make kagent-status` ·
`make ui-url` (kagent UI) · `make board-url` (the board, steps 7–9) · `make vm-shell` (kubectl/cilium inside the VM).

### kagent UI

The UI is reachable directly from the Mac at **`http://<vm-ip>:30082`** (`make ui-url` prints it) via the
NodePort Service in [`k8s-manifests/ui-nodeport.yaml`](k8s-manifests/ui-nodeport.yaml) — no port-forward,
survives restarts. If the VM IP changes, the port stays the same. Alternative: `make dashboard`
(port-forward to <http://localhost:8082>, runs until Ctrl-C).

## Configuration

Every knob is a Make variable (`make VM_MEM=16G vm-create`) or, for secrets, a line in `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `VM_NAME` / `VM_CPUS` / `VM_MEM` / `VM_DISK` / `VM_IMAGE` | `asdlc` / 4 / 12G / 40G / 24.04 | Multipass VM |
| `K3S_VERSION` | *(latest)* | pin e.g. `v1.33.3+k3s1` |
| `CILIUM_VERSION` | `1.20.1` | Cilium CNI |
| `KAGENT_VERSION` | `0.9.12` | kagent Helm chart version (empty = latest) |
| `KUBE_CONTEXT` | `asdlc` | name in `~/.kube/config` |
| `NS` | `kagent` | namespace |
| `.env: GOOGLE_API_KEY` | — | Gemini free tier (default model) |
| `.env: OPENROUTER_API_KEY` | — | optional, `make apply-openrouter` |
| `.env: ANTHROPIC_API_KEY` | — | later; Secret is created automatically when set |

Models are declared in YAML, not variables — that's the point of `ModelConfig`:

- [`k8s-manifests/modelconfig-gemini.yaml`](k8s-manifests/modelconfig-gemini.yaml) — `gemini-3.6-flash` (free)
- [`k8s-manifests/optional/modelconfig-openrouter.yaml`](k8s-manifests/optional/modelconfig-openrouter.yaml) — an OpenRouter `:free` model via `provider: OpenAI` + `openAI.baseUrl`
- to move to Claude later: add a `ModelConfig` with `provider: Anthropic`, `apiKeySecret: kagent-anthropic`, and point the Agent's `modelConfig` at it. Nothing else changes.

## Layout

```
Makefile                      targets + docs (make help)
.env.example                  secrets template → copy to .env
infra/
  README.md                   this file
  scripts/
    lib.sh                    shared helpers, loads .env, defaults
    check-tools.sh            host prerequisites
    vm-create.sh              multipass launch / start
    k3s-install.sh            k3s + Cilium inside the VM
    kubeconfig.sh             host access (backup + merge ~/.kube/config)
    kagent-install.sh         Secrets + Helm install
    smoke-test.sh             one agent call
  kagent/values.yaml          Helm values
  k8s-manifests/              ModelConfig + Agent CRDs (applied by `make apply`)
    optional/                 OpenRouter variants (`make apply-openrouter`)
```

## Step 2 — Coder agent + ToolServer (kmcp)

> **Harness decision (recorded 2026-08-22).** The Coder runs on **no external coding harness**: it is a kagent
> `Declarative` Agent (kagent's ADK-based runtime: LLM + system prompt + MCP tools) over our kmcp-built ToolServer
> (`list_files`, `read_file`, `write_file`, `run_pytest`, `git_commit`, confined to `/workspace`). The brief's
> recommended starting point was mini-SWE-agent; we started with the simpler custom loop because the A2A bridges for
> the candidate harnesses are not native in kagent and the pipeline needed a working Coder first. The "narrow decision
> space" therefore comes from the tool surface, the Tech Lead's `files_allowed`, the orchestrator's deterministic gates
> and the HITL pauses — not from a harness permission model. Swapping in mini-SWE-agent later is contained: a new
> Coder A2A wrapper that reports its actions as the same tool events; the gates, the board and the git-backed
> workspace (brief step 11, the natural moment for it) stay unchanged.

```
make coder-task ─► kagent CLI ─► controller (A2A) ─► Agent "coder" pod (Gemini)
                                                       │ MCP streamable-http  http://toolserver.kagent.svc:3000/mcp
                                                       ▼
                                     MCPServer "toolserver" (kmcp-built image)  ─ list_files · read_file · write_file · run_pytest · git_commit
                                                       │
                                     PVC coder-workspace → /workspace/sample-project (git repo, seeded)
```

The ToolServer is **built and deployed with kmcp** (kagent's MCP tooling) rather than hand-written
manifests — see [`../toolserver/README.md`](../toolserver/README.md) and the brief's
"ToolServer — Build with kmcp" section. Two directions of one protocol: kmcp brings MCP tools *into*
kagent; kagent also exposes every agent *as* an MCP server on the controller's `:8083/mcp`.

| Target | What it does |
|---|---|
| `kmcp-cli` | installs `kmcp` into `/opt/homebrew/bin` (no sudo) |
| `toolserver-test` / `-build` / `-load` / `-deploy` | host tests → `kmcp build` → image into k3s via `infra/scripts/image-load.sh` (no registry) → `kubectl apply -k toolserver/k8s` |
| `toolserver-manifest` | regenerates `toolserver/k8s/base/mcpserver.yaml` with `kmcp deploy --dry-run` |
| `workspace-reset` / `-shell` / `-pytest` | seed, inspect, or test `/workspace/sample-project` inside the ToolServer pod |
| `coder-apply` | `agents/coder/agent.yaml` — Agent with `tools: [{type: McpServer, mcpServer: {name: toolserver, kind: MCPServer}}]` |
| `coder-task` | one bounded task (`TASK="..."` to override); **step 2 is done when it ends `completed` and `make workspace-pytest` is green** |
| `coder-up` | all of the above in order |

Notes: the image is loaded into the node with `imagePullPolicy: Never` (a registry arrives with CI/CD);
the `MCPServer` CR is referenced directly by `kind: MCPServer` (kmcp 0.3 does not generate a
`RemoteMCPServer`); Gemini free-tier rate limits can 429 a multi-call loop — `make apply-openrouter`
gives a second free model.

### Step-2 baseline (2026-08-22)

```
$ make coder-task                       # model: gemini-3.5-flash-lite (ModelConfig gemini-flash-lite)
  task state : completed
  agent reply: Files changed: sample-project/calc.py — added multiply(a, b); divide() now raises
               ValueError on b == 0. Final pytest summary: 5 passed. Commit ID: 00df78f
$ make workspace-pytest
5 passed in 0.01s
00df78f Implement multiply function and raise ValueError on division by zero in divide
0c97113 seed: sample-project with 2 failing tests
```
Two consecutive runs after `make workspace-reset`: both `completed`, ~10 s each, ~11 tool calls per run
(list_files → read_file ×2 → write_file → run_pytest → git_commit), no 429s. ToolServer pod idle ≈ 60 MiB;
VM at 2.5 GiB used.

What did not work: `gemini-3.6-flash` (free tier = **5 requests/minute**) — the loop made 6 tool calls
and died with 429 RESOURCE_EXHAUSTED before committing, although `calc.py` was already fixed. `ModelConfig`
has no retry knob, hence the separate lite model for tool-heavy agents. Model IDs must be taken from the
API (`curl "https://generativelanguage.googleapis.com/v1beta/models?key=$GOOGLE_API_KEY"`), not guessed
(`gemini-3.6-flash-lite` does not exist).

## Step 3 — self-hosted Langfuse (dev mode) + tracing around the Coder

```
ns cert-manager ─┐   ns clickhouse-operator ─┐   ns langfuse ─────────────────────────────────────────────
cert-manager     │   ClickHouse operator     │   langfuse-web :3000 (NodePort 30300) · langfuse-worker
                 └──(operator needs certs)───┘   ClickHouseCluster(1) · KeeperCluster(1) · postgres · valkey · seaweedfs
                                                  all single replica, tiny local-path PVCs (5Gi/1Gi/1Gi/1Gi/2Gi)
ns kagent: controller + every agent pod ── OTLP http/protobuf + Basic auth ──► …/api/public/otel/v1/traces
Mac: make trace-test → experiments/trace_coder.py (@observe root → A2A → tool/generation children) ──► same project
```

Deliberately **not** Langfuse Cloud and not docker-compose: the official `langfuse-k8s` chart (2.0.0,
Langfuse 4.4.0) on the same k3s, so the Helm/k8s mechanics are real — three charts, CRDs, namespaces, one
Secret feeding five components, PVCs — but single-replica dev mode, no HA (a later learning step).

| Target | What it does |
|---|---|
| `langfuse-install` | cert-manager v1.20.2 → ClickHouse operator 0.0.5 → CRD waits → Secret (generated once, never rotated) → `helm upgrade --install langfuse` with [`langfuse/values.yaml`](langfuse/values.yaml) → bounded waits |
| `langfuse-url` / `langfuse-status` | UI address + login user · pods, PVCs, ClickHouse CRs, node usage |
| `langfuse-otel` | Secret `kagent/langfuse-otel` (Basic-auth header) + agent restart; tracing itself is enabled in [`kagent/values.yaml`](kagent/values.yaml) (`otel.*`) |
| `trace-test` | one Coder task through [`../experiments/trace_coder.py`](../experiments/trace_coder.py); prints the trace URL |
| `langfuse-uninstall` | removes the release **and its PVCs** (asks first); operator + cert-manager stay |
| `langfuse-up` | all of the above |

**Project + API key:** created headlessly on first boot (`LANGFUSE_INIT_*` env from the Secret): org/project
`asdlc`, key pair = `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY`, first user = `LANGFUSE_INIT_USER_EMAIL`/`…_PASSWORD` —
all generated into `.env` by `make langfuse-install` if missing. Check: `curl -u $PK:$SK http://<vm-ip>:30300/api/public/projects`.

**Two views of one Coder run in the same project:** the wrapper script (`@observe()` root, a `tool` observation per
tool call with args/result, a `generation` per model turn with token usage from the A2A metadata) and the pod's own
OpenTelemetry spans (kagent-core instruments httpx/GenAI; `OTEL_SERVICE_NAME=coder`).

Things learned the hard way (all encoded in the scripts/values now):
- `langfuse-web` needs ≥ ~2 GiB: Node sizes its heap from the container limit and dies with *JavaScript heap out of
  memory* at 1.5 GiB → limit 2.5 GiB + `NODE_OPTIONS=--max-old-space-size=2048`.
- Chart 2.0.0 quirk: when salt/encryptionKey/nextauth.secret are all provided, it still renders an **empty**
  `langfuse-app` Secret and the next `helm upgrade` fails on `index $existing.data` → the install script deletes that
  empty Secret before every upgrade (nothing is lost; pods read our `langfuse` Secret).
- kagent's controller **forwards all of its `OTEL_*` env to every agent pod and those win** over per-agent values →
  enable tracing and set the endpoint in the kagent chart values, keep only service name/protocol/header per agent,
  and never put `OTEL_SERVICE_NAME` in `controller.env`.
- kagent passes the OTLP endpoint verbatim (no `/v1/traces` appended) → use the full
  `…/api/public/otel/v1/traces` or every batch 404s against a Next.js page.
- Langfuse 4 runs in *events_only* mode: the v3 `GET /api/public/traces` API is gone; read data with
  `GET /api/public/v2/observations?fromStartTime=…&toStartTime=…`. The Python SDK is v4: `propagate_attributes()` for
  tags/metadata, `update_current_span()` on the root for trace input/output (no `update_current_trace`).

### Step-3 baseline (2026-08-22)

```
$ make trace-test
{"llm_turns": 8, "tool_calls": 7, "tools": ["git_commit","list_files","read_file","run_pytest","write_file"],
 "usage": {"input": 17715, "output": 361, "total": 18076}, "state": "completed", "seconds": 9.19}
trace: http://192.168.252.3:30300/project/asdlc/traces/014b6a35aa3c0bbcce4139628e838653
```
Pod-side export after the path fix: 0 failed batches per run. Node usage with kagent + Langfuse idle: ≈7.1 GiB / 11 GiB
(`kubectl top nodes` 59 %), 0.8 CPU. PVCs: ClickHouse 5Gi, keeper 1Gi, postgres 1Gi, valkey 1Gi, seaweedfs 2Gi (nominal).

## Step 4 — Orchestrator (separate Deployment) driving the Coder over A2A

```
make orch-task ─► http://<vm-ip>:30084  POST /tasks ─► orchestrator (ns asdlc, FastAPI, no LLM)
                                                         │ state machine queued → running → completed | failed, attempts[]
                                                         │ JSON snapshot on PVC /state (Postgres in step 5)
                                                         │ declared graph: orchestrator/config/pipeline.yaml (ConfigMap)
                                                         ▼ A2A message/send + W3C traceparent
                                   kagent-controller ─► coder pod ─► toolserver / workspace
```

The brief's central component: it **holds the state and invokes agents; agents never call each other**. It is a
deterministic Python service ([`../orchestrator/`](../orchestrator/README.md)), built with a hand-written Dockerfile,
loaded into the node like the ToolServer, deployed with **our own Helm chart** (`orchestrator/chart`, `make orch-deploy`).
It has a small built-in UI at **http://<vm-ip>:30084/** (submit a goal, live task list, report + trace link) and
OpenAPI docs at `/docs` — the real UI of step 7 will talk to the same API.

| Target | What it does |
|---|---|
| `orch-test` | offline tests (FakeA2A over a real A2A fixture): state machine, persistence, API |
| `orch-build` / `orch-load` / `orch-deploy` | image → node → Secret `langfuse-keys` + `helm upgrade --install orchestrator/chart --wait` + `/healthz` |
| `orch-lint` / `orch-template` / `orch-uninstall` / `orch-ui` | lint + render the chart offline · uninstall (state PVC kept) · print the UI address |
| `orch-task GOAL="…"` | `POST /tasks`, poll every 2 s (≤ 5 min), print state/summary/report/trace URL |
| `orch-status` / `orch-logs` / `orch-url` / `orch-redeploy` | the usual |
| `orch-up` | all of the above |

**One trace across three services.** The orchestrator wraps each task in a Langfuse trace and its (httpx-instrumented)
A2A call carries `traceparent`; the kagent controller forwards it to the agent pod. Result for one task: spans from
`orchestrator`, `kagent-controller` and `coder` in the same trace (15 + 15 + 70 observations, 17 generations with
token usage) — see the baseline. The orchestrator's own observations (generation per model turn, tool per call) are
built from the A2A history, so they exist even if an agent's pod-side export is off.

Things learned:
- Helm (like kustomize) only sees files inside the chart, so the agent graph lives in `chart/values.yaml` (`graph:`) and is
  rendered into the ConfigMap; `config/pipeline.yaml` stays the local-run default and a unit test keeps the two identical.
  A `checksum/config` annotation rolls the pod when the graph changes; the PVC carries `helm.sh/resource-policy: keep`.
- Migrating kustomize-created objects into a Helm release: Helm refuses to adopt resources it did not create unless they
  carry `meta.helm.sh/release-name`/`release-namespace` annotations and the `app.kubernetes.io/managed-by: Helm` label —
  the state PVC was adopted that way (tasks kept), the rest was deleted and recreated by the chart.
- `Recreate` strategy because the state PVC is ReadWriteOnce; readiness on `/healthz`.
- Langfuse keys reach our components as Secret `asdlc/langfuse-keys` (`infra/scripts/langfuse-keys-secret.sh`), which
  also carries `LANGFUSE_PUBLIC_URL` so `task.trace_url` is clickable from the Mac.

### Step-4 baseline (2026-08-22)

```
$ make orch-task
  ✔ task 0d91f855edb5 accepted
  state      : completed
  attempt    : #1 agent=coder a2a=completed seconds=9.45
  summary    : llm_turns=8 tool_calls=7 tokens=18126
  trace      : http://192.168.252.3:30300/project/asdlc/traces/b4eb386f…
  report     : Files changed: sample-project/calc.py — added multiply(); divide() raises ValueError on b == 0.
               Final pytest summary: 5 passed. Git commit id: 1998906
```
Unknown agent → `failed` with `unknown agent 'nope' (not in the declared pipeline)`; pod restart keeps the tasks
(PVC snapshot); `make workspace-pytest` → 5 passed with the Coder's commit; orchestrator pod ≈ 60 MiB.

## Step 5 — Testing agent, the Coder↔Testing loop with escalation, Postgres state

```
POST /tasks ─► queued ─► [implement: coder] ─gate coder_evidence─► [verify: testing] ─gate testing_verdict─► completed
                              ▲                                              │ fail (feedback_for_coder)
                              └────────── loops < max_loops ─────────────────┘
                                          loops == max_loops ──► escalated (a human must look — HITL in step 8)
                        transport / A2A errors (after 429 backoff retries) ──► failed
```

- **Testing agent** ([`../agents/testing/agent.yaml`](../agents/testing/agent.yaml)): a read-only verifier — tools
  `list_files`, `read_file`, `run_pytest` only — that must run the tests and end with a JSON verdict
  (`{"verdict", "summary", "failures", "feedback_for_coder"}`). It cannot change the workspace, so the loop can't be
  gamed by rewriting tests.
- **Gates are deterministic and evidence-based** (`orchestrator/asdlc_orchestrator/gates.py`): `coder_evidence` = the
  Coder's last `run_pytest` result says `passed=true` and no `write_file` touched `tests/`; `testing_verdict` = the
  Testing agent's own `run_pytest` passed **and** its verdict JSON says `pass`. Prose never counts — an agent claiming
  "all green" without a passing `run_pytest` fails the gate.
- **The loop** (`service.py`): the declared graph (`config/pipeline.yaml` = chart `values.graph`) says where a failed gate
  goes (`on_fail`) and how many consecutive failures are allowed (`max_loops`, default 3). Feedback from the gate (and
  the verdict's `feedback_for_coder`) is handed to the next attempt. Exhausted loops → terminal state **`escalated`**
  with the collected feedback. Gemini 429s are retried with backoff (30 s × n, 3 tries) — an infrastructure failure is
  not an agent failure.
- **Postgres** (`groundhog2k/postgres` subchart of the orchestrator chart, namespace `asdlc`): tasks are JSONB documents
  (`tasks(id, state, created_at, updated_at, doc)`) behind the same `TaskRepository` seam; one Secret
  (`orchestrator-postgres`, generated once by `infra/scripts/orch-db-secret.sh`) feeds Postgres and the orchestrator's
  `PG*` env; the old JSON snapshot is imported once when the table is empty.

| Target | What it does |
|---|---|
| `testing-apply` | the Testing agent CRD + wait Ready |
| `orch-deps` / `orch-deploy` | `helm dependency update` (postgres subchart) · secrets + `helm upgrade --install --wait` |
| `orch-test` / `orch-test-db` | offline tests (gates, loop, API) · Postgres repository tests against a throwaway `postgres:18` container |
| `orch-task` | follows the loop: prints each attempt with its step, gate result and reasons |
| `loop-demo` | impossible goal with `MAX_LOOPS=1` → `escalated` |
| `orch-db-shell` | `psql` into `orchestrator-postgres-0` |
| `dbgate-deploy` / `dbgate-url` / `dbgate-logs` | the Data UI (below) |

Things learned:
- MCP tool results arrive in the A2A history as `{"content": [{"text": "<json>"}], "structuredContent": {...}}` — the
  gates read the structured payload (`a2a.normalize_tool_response`), not the raw envelope.
- Old documents lack new fields: a `model_validator(mode="before")` derives `Attempt.step` for pre-step-5 records and the
  loaders skip (and log) anything unreadable instead of crash-looping the service — the first deploy did exactly that.
- A Helm chart dependency is a real workflow: `Chart.yaml` `dependencies` → `helm dependency update` → `Chart.lock`
  (committed) + `charts/*.tgz` (ignored); the subchart's Service is `<release>-postgres`; a `wait-for-db` init container
  plus asyncpg connect retries make startup order irrelevant.
- pytest collects any `test*`-prefixed function — a helper called `testing_result` was silently "run"; `python_functions = ["test_*"]`.

### Data UI — one browser over every datastore

`make dbgate-deploy` runs **DbGate** (`dbgate/dbgate:7.2.5-alpine`, [`dbgate/dbgate.yaml`](dbgate/dbgate.yaml)) at
**http://<vm-ip>:30085** with five connections pre-configured from the existing Secrets
([`scripts/dbgate-secret.sh`](scripts/dbgate-secret.sh) copies the credentials into `asdlc/dbgate-connections`):

| Connection | What you see |
|---|---|
| `orchestrator Postgres (asdlc)` | `tasks` — every task as a JSONB document (`doc`), state/timestamps as columns |
| `kagent Postgres` | kagent's sessions, A2A tasks, events |
| `Langfuse Postgres` | projects, API keys, prompts, users |
| `Langfuse ClickHouse` | `events_core` / `events_full` (Langfuse 4 stores everything as events; `traces`/`observations` stay empty) |
| `Langfuse Valkey (Redis)` | ingestion queues / cache |

No login (local dev); saved queries live in an `emptyDir` — connections are env-driven, so nothing important is lost
on restart. Re-run `make dbgate-deploy` after any of the source Secrets change.

### Step-5 baseline (2026-08-22)

```
$ make orch-task
  attempt #1  implement/coder   completed  gate=coder_evidence:✔   8.54s
  attempt #2  verify/testing    completed  gate=testing_verdict:✔  4.57s
  state      : completed   loops=0/3   attempts=2      tokens: 26178   tool calls: 11
$ make loop-demo            # impossible goal, MAX_LOOPS=1
  attempt #1  implement/coder   failed     gate=coder_evidence:✘ (agent ended in state 'failed')
  attempt #2  implement/coder   failed     gate=coder_evidence:✘ (agent ended in state 'failed')
  state      : escalated   loops=1/1   attempts=2   escalation: coder_evidence failed 2 times (max_loops=1)
```
`kubectl -n asdlc get pods` → `orchestrator-postgres-0` Running; `/healthz` → `repository: postgres`; the six step-4 tasks
were imported; a pod restart keeps all eight tasks. One Langfuse trace per task holds both agents' observations
(14 generations with usage for the happy path).

## Step 6 — the full pipeline: PDM → Architect → Tech Lead → Coder ↔ Testing, with human approvals

```
requests/*.md ─make feature─┐   UI form ─┐   POST /features ─┐
                            └────────────► FeatureRequest ─► task (pipeline "feature")
spec(pdm) ⏸ → design(architect) ⏸ → plan(techlead) ⏸ → for each plan task: implement(coder) ⏸ → verify(testing) ⏸ → completed
   gates: spec_schema · adr_schema · plan_schema · coder_scope (files_allowed) · testing_verdict      ⏸ = awaiting_approval
   a failed gate loops back with feedback (per-step max_loops) → escalated;  approve | request changes (comment → re-run) | cancel | retry
```

- **Requirements inlet**: a FeatureRequest (title, markdown description, constraints, out-of-scope, acceptance hints, project)
  from a file under [`../requests/`](../requests/README.md) (`make feature FILE=…`), the UI form, or `POST /features`.
  The PDM gets it verbatim and saves a copy to `docs/requests/<task-id>.md` in the workspace.
- **Contracts** ([`schemas.py`](../orchestrator/asdlc_orchestrator/schemas.py)): `Spec` (user stories + given/when/then criteria),
  `ADR` (≥2 options, decision, interfaces, risks), `Plan` (1–3 work items with `files_allowed` + checkable criteria). The JSON
  schema is injected into each prompt; the gate validates what the agent **wrote to the workspace** (`write_file` content is
  the artifact — evidence and document are the same thing), falling back to JSON echoed in the answer; validation errors are
  fed back for the re-run. Downstream agents get bounded digests (spec → Architect, spec+ADR → Tech Lead, one work item +
  ADR interfaces → Coder, the item's criteria → Testing) and can `read_file` the full documents.
- **HITL** ([`service.py`](../orchestrator/asdlc_orchestrator/service.py)): the engine runs **one attempt per `advance()`**, persists
  the cursor (pipeline, step, work item) and stops in `awaiting_approval` after every step marked `approval: true`. Decisions via
  `POST /tasks/{id}/decision`: `approve`, `changes` (comment → the same step re-runs, not counted as a loop), `cancel`, and
  `retry` for escalated tasks. A restart re-schedules running tasks at the cursor; paused tasks are untouched.
- **Models**: Gemini on **Vertex AI** (ModelConfig `gemini-vertex`, project `asdlc-260822-bf60`, `us-central1`), paid by the
  GCP trial credit (the Developer API is excluded from it). `make vertex-setup CONFIRM=yes` prints and runs each gcloud change;
  `make vertex-secret` renders the ModelConfig; `make vertex-probe` proves it with the `hello` agent.

| Target | What it does |
|---|---|
| `vertex-setup` / `vertex-secret` / `vertex-probe` | GCP project, billing, API, service account, key → Secret + ModelConfig → 5-call probe |
| `agents-apply` | all six agent CRDs (hello, coder, testing, pdm, architect, techlead) |
| `feature FILE=…` (`AUTO=1`) / `feature-demo` | submit a request and follow it to its first stop |
| `pending` · `approve ID=` · `changes ID= COMMENT=` · `retry ID= COMMENT=` · `cancel ID=` | the human side, from the terminal (or the UI at :30084) |

Things learned:
- Vertex in `us-central1` serves `gemini-2.5-flash(-lite)` but **not** the 3.x-lite models (404 "publisher model not found");
  API enablement on a brand-new project flaps for a minute or two (200/404 alternating).
- `gemini-2.5-flash-lite` fails with *"Malformed function call"* when a tool argument carries a large JSON document (the PDM's
  `write_file` of the spec) → document agents need `gemini-2.5-flash`; the artifact gate now reads the written file so the
  agents no longer have to echo the whole JSON twice.
- New IAM bindings need ~1 min before Vertex stops answering 403.
- Paths are relative to the *workspace* in the ToolServer but the prompts say "relative to the project directory": the agents
  wrote `docs/…` at the workspace root (gates accept both; downstream agents find them). Tighten in step 7.
- zsh: `"$m:generateContent"` parses `:g` as a modifier and mangles URLs — write `${m}:…`.

### Step-6 baseline (2026-08-22)

`make feature FILE=requests/add-power-and-sqrt.md` → task `9089ce873af4`, **completed** after 13 attempts and 10 decisions:
spec (3 × malformed tool calls on flash-lite → escalated → `retry` on 2.5-flash ✔) → design ✔ → *request changes* → design ✔ →
plan ✔ (2 work items) → implement[0] ✔ → verify[0] **✘** (Testing caught `sqrt` implemented out of scope) → implement[0] ✔
(removed it) → verify[0] ✔ → implement[1] ✔ → verify[1] ✔. Workspace: `16 passed`, commits `38312b6`, `320362d`;
`docs/spec.json`, `docs/adr/0001-decision.json`, `docs/plan.json`, `docs/requests/9089ce873af4.md`. A pod restart while paused
kept the task. Tokens 202 k in / 11 k out on `gemini-2.5-flash` ≈ **$0.09**. One Langfuse trace for the whole feature
(orchestrator + controller + agent spans).

### Where to see the cost

- **Google Cloud (Vertex AI):** Billing → *Reports*, filter **Project = asdlc-260822-bf60** and **Service = Vertex AI**; group by SKU to
  see "Gemini 2.5 Flash … input/output tokens". Billing data lags a few hours. The remaining trial credit is on Billing →
  *Overview* (credits). Direct link: `https://console.cloud.google.com/billing/<your-billing-account>/reports?project=asdlc-260822-bf60`.
  Set a budget under Billing → *Budgets & alerts* (e.g. $5) — alerts only, GCP has no hard cap.
- **Langfuse:** every trace shows tokens and **cost** (Tracing → Traces, the *Cost* column and the trace detail; the home
  *Dashboard* aggregates cost per model/day). Langfuse prices only generations whose `model` matches an entry under
  Settings → *Models*; self-hosted 4.4 ships Gemini 1.x only, so `make langfuse-models` registers `gemini-2.5-flash(-lite)`
  (Vertex list prices) and the orchestrator labels its generations with the real model (`coderModel` in the chart values).
  Only the orchestrator's observations carry token usage — kagent's pod-side spans do not — and prices apply from the moment
  they are registered (earlier traces stay at $0).

## Step 7 — the live UI: a strip board over SSE, with the HITL rail, cost ticker and trace links

```
browser ◄── GET /api/events (SSE) ◄── nginx (ui pod, NodePort 30086) ◄── orchestrator /events ◄── EventHub ◄── engine (_save, status)
browser ──► POST /api/features · POST /api/tasks/{id}/decision ──► nginx ──► orchestrator        /cost ──► Langfuse metrics API
browser ──► "View trace" ─────────────────────────────────────────────────────────────────────► Langfuse /project/asdlc/traces/<id>
```

- **The board** ([`../ui/`](../ui/README.md)): an air-traffic-control strip board — a strip per task, a bay per agent
  (PDM → Architect → Tech lead → Coder ⟲ Testing), the Coder↔Testing loop drawn as a **holding pattern** with the attempt
  counter (`attempt 2/4`), a persistent **Clearance** rail for decisions (Approve · Request changes (note) · Reject task;
  Retry for escalated strips), a live status line and "$X.XX today" in the header. Vite + React 19 + Tailwind 4 + shadcn/ui,
  built into an nginx image ([`../ui/Dockerfile`](../ui/Dockerfile)), deployed by [`../ui/chart`](../ui/chart) as its own
  Deployment + Service; nginx proxies `/api/` → `orchestrator.asdlc.svc:8080` with `proxy_buffering off` (SSE).
- **One stream, one direction** ([`events.py`](../orchestrator/asdlc_orchestrator/events.py), `GET /events` in
  [`app.py`](../orchestrator/asdlc_orchestrator/app.py)): every persisted task change and every status line is published to an
  in-process hub; a stream starts with a `snapshot` of all tasks, then `task` / `status` frames with increasing ids. Keepalive
  comment every 15 s, `retry: 1000`; a reconnecting browser sends `Last-Event-ID` and the server replays from a 500-event ring
  buffer, so a dropped connection loses nothing. No WebSocket, no polling.
- **Live status lines** ([`a2a.py`](../orchestrator/asdlc_orchestrator/a2a.py) `send_task_live`): the engine now calls the
  agent with A2A **`message/stream`** — kagent streams one `status-update` per agent message, so every tool call becomes a
  line such as `coder · write_file sample-project/calc.py` or `testing · run_pytest sample-project — 2 failed, 3 passed` the
  moment it happens; the stream ends when the run ends (same semantics as the old blocking call) and the full task is then
  read with `tasks/get`. The engine adds its own lines: attempt start, gate verdicts, `sending back to implement (attempt
  2/4)`, escalation, `waiting for your decision after plan`, and each decision. A broken stream re-attaches with
  `tasks/resubscribe`; a server without streaming makes the engine fall back to the blocking send.
- **Cost ticker** ([`cost.py`](../orchestrator/asdlc_orchestrator/cost.py), `GET /cost?since=`): Langfuse's own numbers —
  `GET /api/public/v2/metrics` with `sum(totalCost)` over observations since the browser's local midnight, cached 30 s.
  Needs the model prices from `make langfuse-models` (otherwise the sum is $0.00).
- **Trace links**: every bay, every attempt row and the rail link to `LANGFUSE_PUBLIC_URL/project/asdlc/traces/<trace_id>` —
  the trace *is* the log viewer; nothing is rebuilt.
- **Demo backend** ([`demo.py`](../orchestrator/asdlc_orchestrator/demo.py), `make board-demo`): the real engine, API, SSE
  and HITL with canned agent results replayed with small delays — the board animates deterministically without a cluster,
  a model or a cent. `make board-e2e` runs Playwright against it (see the list in [`../ui/README.md`](../ui/README.md)).

| Target | What it does |
|---|---|
| `board-install` | `npm ci` in `ui/` + Playwright's Chromium |
| `board-demo` / `board-dev` / `board-dev-cluster` | demo backend on :8080 · Vite on :5173 with `/api` → demo · `/api` → the cluster (NodePort 30084) |
| `board-typecheck` / `board-e2e` | `tsc -b` · Playwright against the demo backend (headless) |
| `board-lint` / `board-deploy` | chart render check; (since step 13) `board-deploy` rolls the whole prod environment through `charts/asdlc` (board on NodePort 30086) |
| `board-redeploy` / `board-url` / `board-logs` / `board-uninstall` | rebuild + reload + rollout restart · address · nginx logs · remove |
| `board-smoke` | one live run on the deployed board: file `requests/add-power-and-sqrt.md`, watch the PDM's status lines, approve the spec, check the trace link and the ticker (≈ $0.02) |
| `board-up` | everything for step 7, in order |

### Step-7 baseline (2026-08-22)

`make board-e2e` (demo backend, headless Chromium): 2 passed in 18 s — the full feature flow over SSE with one page load,
Request changes / Approve / Reject from the rail, `attempt 1/4 → 2/4` in the holding pattern, reconnect + replay with the
server closing the stream every 8 events. `make board-smoke` on <http://192.168.252.3:30086> (3.0 min, real agents): task
`e41cdd879f8a` filed from the board → `pdm · list_files / read_file / write_file …` status lines through nginx → **hold after
spec** (29 s, 4 tools, 17.6 k tokens) → *Approve* from the rail → Architect attempt 2 **failed** the `adr_schema` gate
(no `write_file` evidence, 118 s — listed under "Failed attempts" on the rail) → re-run → passed (33 s) → hold after design.
"View trace" → `http://192.168.252.3:30300/project/asdlc/traces/f77907a3c692156da20b4d0af4a7701a`; the ticker moved
$0.00 → $0.09 during the run (Langfuse's `sum(totalCost)` for the day: $0.11 afterwards). The strip is left on hold for a look —
`make cancel ID=e41cdd879f8a` clears it.

### Step-7 traps

- `helm upgrade` with the same image tag (`:dev`) changes nothing in the pod spec, so the pod keeps running the **old** image
  after `*-load`. `make orch-redeploy` / `make board-redeploy` do the rollout restart.
- SSE through nginx needs `proxy_buffering off` (and the API sends `X-Accel-Buffering: no`); without it events arrive in
  4 kB batches and the board looks frozen.
- Streaming test clients (httpx `ASGITransport`, Starlette's `TestClient`) buffer the **whole** response: a test of an
  endless stream must make the server close it (`SSE_DROP_EVERY=N`) or it waits forever. `pytest-timeout` (60 s) now guards
  the suite; macOS has no `timeout` binary, so don't rely on one in the Makefile.
- A burst of replayed events renders in one React frame: the header keeps only the latest status line (by design); tests
  that need every line collect them from the stream itself, not from the DOM.
- **Never wait for a terminal A2A task state.** When an agent's run ends without a final text (Gemini does that now and
  then, even after real tool work), kagent leaves the task `working` forever. The run's end is signalled by the blocking
  call returning or the `message/stream` stream closing — the first live-path attempt (non-blocking send + `tasks/get`
  polling) waited for `completed` and froze the Coder bay at "working". Likewise a run that did tool work but ended
  without text is *not* a silent failure: the gate judges it, the engine does not re-run it.
- `task.loops` is the budget of one loop group (implement ↔ verify); it resets when the pipeline moves to a new step —
  before the fix the design stage's one failure showed up as `attempt 2/4` on the Coder's first attempt.
- **Testing needs the change list, not the tree.** The verifier flagged `tests/test_power.py` / `tests/test_sqrt.py` —
  written by the *previous* feature — as "unauthorized files created" although the Coder had written nothing. Every
  attempt now records its `write_file` paths and commits (`summary.writes` / `summary.commits`), the verify prompt hands
  Testing that list as the only scope evidence, and the Clearance rail shows it ("wrote: …"). Re-verification of the same
  work item passed in 15 s. Longer term: a read-only `git_diff` tool on the ToolServer would make the evidence git's.
- Keep a just-filed strip selected even before its first SSE event arrives — otherwise the default-selection logic snaps
  back to the newest existing strip and the rail shows no buttons.

## Step 8 — real HITL: kagent tool-approval gates, cascading to the board, durable across restarts

```
coder run … write_file, run_pytest … git_commit?  ──kagent requireApproval──►  run paused (A2A task input-required)
   orchestrator: tool_policy[git_commit] = human ──► task.pending = {kind: tool, git_commit + args, a2a task, context}
                                                     state = awaiting_approval ──SSE──► rail: "CODER ASKS TO COMMIT"
   [Allow commit] ──► message/stream INTO THE SAME A2A TASK with {"decision_type": "approve"} ──► the tool runs ──► gate ──► …
   [Reject with a reason] ──► {"decision_type": "reject", "rejection_reason": …} ──► the model is told, adapts, continues
   [Reject task] ──► task cancelled (kagent keeps its paused task record; nothing runs)
   orchestrator restart / Coder pod restart while paused ──► the pause and the resume still work (everything is persisted)
```

Steps 6–7 gave the *step-level* half of HITL (pause after every hand-off, decide on the board, escalation as a stop point).
Step 8 adds approval **before an agent acts**: kagent pauses the agent's run on a gated tool call; the orchestrator turns
that into a decision on the board; the decision resumes the *same* agent run.

- **What pauses** is kagent's business: `requireApproval: [git_commit]` on the Coder `Agent`
  ([`../agents/coder/agent.yaml`](../agents/coder/agent.yaml)); the runtime's before-tool callback asks ADK for a
  confirmation and the A2A task goes to `input-required` with an `adk_request_confirmation` call whose
  `originalFunctionCall` is the real call.
- **Who answers** is the pipeline's business: `tool_policy` per step in
  [`../orchestrator/config/pipeline.yaml`](../orchestrator/config/pipeline.yaml) (`human` — the default for unlisted
  gated tools, `auto` — approve with an audit line, `scope` — `write_file` inside `files_allowed`/the artifact path → auto,
  else human). Chosen default: **commits only** — `git_commit: human` on the implement steps; `write_file` keeps being
  judged after the fact by the gates.
- **Protocol** ([`hitl.py`](../orchestrator/asdlc_orchestrator/hitl.py), one module on purpose — kagent `main` already has a
  newer "HITL extension" format): pause = the confirmation call + `kagent_is_long_running: true` → `input-required`;
  resume = a user message into the same task (`taskId`, `contextId`) with a DataPart `{"decision_type": "approve" |
  "reject", "rejection_reason"}`. [`policy.py`](../orchestrator/asdlc_orchestrator/policy.py) decides; the engine
  ([`service.py`](../orchestrator/asdlc_orchestrator/service.py) `_handle_approvals`, `_resume_attempt`, `_decide_tool`)
  pauses inside the attempt (`Pending.kind = tool` with the A2A ids), records every answer on the attempt (`approvals`,
  auto or human), resumes on `advance()` after the decision (so a restart between the two is harmless), and auto-rejects
  a call the reviewer already rejected in the same attempt (no ping-pong).
- **Board**: the Clearance rail's `tool` mode — the call (message, path), what the agent wrote so far, why it paused,
  **Allow commit** / **Reject with a reason** / **Reject task**; the strip reads `hold · commit`; the attempts table lists
  approvals. `make pending` prints the ask; `make approve|changes|cancel ID=` answer it like a step decision.
- **Demo backend**: the canned Coder pauses before `git_commit` (`DEMO_TOOL_APPROVAL=1`), so `make board-e2e` drives
  Allow / Reject with a reason / reload-during-a-pause without a cluster.

| Target | What it does |
|---|---|
| `hitl-apply` | re-apply the Coder Agent with `requireApproval: [git_commit]`, wait Ready |
| `hitl-smoke` | live: a `code` task pauses before the commit → `RESTART=1|coder|both` restarts the orchestrator / the Coder pod while paused → `DECISION=approve|changes|cancel` (+ `COMMENT=`) → follow to the end, show the workspace's last commit (≈ $0.01) |
| `pending` / `approve` / `changes` / `cancel` | unchanged; they now show and answer tool asks too |

### Step-8 baseline (2026-08-22)

`make orch-test` 84 passed (protocol parsing, policy, pause/resume/reject/cancel, repeated-ask guard, restart durability,
resume retries, API, demo). `make board-e2e` 2 passed: Allow commit, Reject with a reason, reload during a pause.
Live, real Coder on Vertex `gemini-2.5-flash`:

- `make hitl-smoke RESTART=1` → task `1f0dc88d0452`: the Coder wrote `clamp()` and asked to commit → **orchestrator
  restarted while paused** → Allow → the first `git_commit` call failed in the ToolServer (no `path`), the Coder asked
  again with `path` (a new call → a second Allow) → commit `5c087b7` landed → Testing passed → completed. 2 approvals on
  one attempt, one trace.
- `make hitl-smoke RESTART=coder DECISION=changes COMMENT='…CALC-7…'` → task `31b6053cd6a7`: paused → **Coder pod
  restarted while paused** → the resume retried until the new pod answered, kagent found the pending confirmation in the
  controller-held session → the rejection reason reached the model → it re-asked the identical commit twice (auto-rejected
  by the guard) and finished without committing → gate ✔, Testing ✔, completed (78 k tokens ≈ $0.03 for the back-and-forth).
- The same pause on the board: "CODER ASKS TO COMMIT" with the message, "wrote: sample-project/calc.py · 6 tool calls",
  Allow / Reject with a reason / Reject task; the strip reads `hold · commit`.

### Step-8 traps

- **A paused task is not a failed one.** `input-required` with no final text looks exactly like the "silent failure" the
  engine retries — the first live run re-sent the Coder twice. `hitl.is_paused()` short-circuits every retry/failure path.
- **The agent may ask again, legitimately.** The Coder's first `git_commit` lacked `path` (the ToolServer answered
  "'.' is not a git repository"), so after Allow it called `git_commit` again with `path` — a *different* call, a second
  pause, a second Allow. Only an identical call after a *rejection* is auto-rejected. (The Coder prompt now says to pass
  `path`.)
- **Resume into the same task and the same session**: `taskId` *and* `contextId` from the paused task; kagent finds the
  pending confirmation in the ADK session (kept in the controller), which is why a Coder pod restart does not lose it.
- **A resume must retry.** Right after a Coder pod restart the new pod refuses connections for a few seconds; the first
  version turned that into a failed task and lost the reviewer's decision. Now: 6 retries with backoff on transport
  errors, and if the agent still cannot be reached the task goes back to its pause with the ask open ("decide again").
- Rejecting with a reason does not guarantee the model obeys it: it may re-ask the identical call — the guard
  auto-rejects repeats; `Reject task` is always available.
- `continue` inside a `case` that is not in a loop is a bash error — `make pending`'s tool branch learned that.

## Step 9 — UI v2 from the mockups: seven screens in the Nocturne skin, and the backend they needed

```
/            Fleet          stat band · one row per strip with a pill per step · per-strip cost · Clearance rail · status stream
/file        File a request the FeatureRequest form · "what will run" from /config · comparable cost from Langfuse + stats
/clearance   Approval gate  spec / adr / plan / evidence tabs · structured gate checks · history · Approve — <next> / changes / reject
/triage      Failure triage attempts side by side · pytest + feedback + escalation · diffstats · retry from Coder / Tech lead / Architect
/agents      Agents & tools Agent CRDs from the cluster (RBAC) · requireApproval · calls per tool (Langfuse) · stat cards
/cost        Cost & tokens  Langfuse metrics on ONE layer: KPIs · by agent first pass vs retries · daily · by model · top strips
/audit       Audit          the persisted event log · filters · search · load earlier · export JSON
/strips      Strips         the step-7 board inside the shell
```

The user's design handoff (`UI mockups for agentic-sdlc.zip`) fixed layout, density, hierarchy and copy; the skin was
confirmed as **Nocturne as drawn** (dark, Inter + IBM Plex Mono, 8 px cards) — the step-7 light board's tokens are mapped
onto it so the strip view survived the swap. [`../ui/README.md`](../ui/README.md) documents the screens and the tests.

**What the backend gained** (the handoff's "endpoint readiness" column, closed):

- **One cost layer** ([`cost.py`](../orchestrator/asdlc_orchestrator/cost.py)). Every LLM call was reported by four
  instrumentation layers (the agent pod's `generate_content`, `gemini.generate_content`, `call_llm` spans and our own
  `llm-turn` generations), so the ticker summed the same money ~4× ($0.39 vs $0.087 for the day). All cost queries now filter
  `name contains "llm-turn"` — the orchestrator's generations, recorded from kagent's usage metadata and priced by Langfuse.
  `GET /cost/strips` groups by trace id (Langfuse needs `row_limit` + `orderBy` for that dimension); `GET /cost/summary?range=`
  attributes each trace's cost to attempts by token share and marks retries (an attempt that is not the first of its
  step + work item), then rolls up per agent, per day (`timeDimension`) and per model. Generations are named
  `"<agent> · llm-turn #n"` so Langfuse can group by agent on its own.
- `GET /stats` ([`stats.py`](../orchestrator/asdlc_orchestrator/stats.py)): in flight, awaiting (incl. tool asks), escalated,
  done today, gate pass rate over the last 40 gated attempts, typical duration.
- **Structured gate checks** (`GateResult.checks`, [`gates.py`](../orchestrator/asdlc_orchestrator/gates.py)): every gate lists
  its checks (`plan_schema`: document validates · every task has a title / files_allowed / acceptance criteria · ≤ 3 tasks ·
  written to docs/plan.json); reasons are the failed checks. The approval gate shows them; scope drift vs. the ADR is computed
  on the page (plan files not in `adr.files_touched`).
- **Evidence for triage**: `attempt.evidence.pytest` (summary + output tail), and the ToolServer's `write_file` now returns
  `lines_added` / `lines_removed` (difflib) → `summary.diffstat` per attempt.
- **Retry from an earlier agent**: `POST /tasks/{id}/decision {"decision": "retry", "from_step": "design"}` rewinds the cursor,
  drops the artifacts produced from that step on, resets the loop counter — the brief's hierarchical escalation, decided by
  the human from triage.
- **Cluster view** ([`k8s.py`](../orchestrator/asdlc_orchestrator/k8s.py), chart `serviceaccount.yaml` + `rbac.yaml`): the
  orchestrator reads Agents, ModelConfigs, MCPServers and Deployments in the `kagent` namespace through the Kubernetes API
  with its ServiceAccount (get/list only) — the Agents page shows models, tools, `requireApproval` and readiness as they are.
- **Audit log** (`events` table, [`store.py`](../orchestrator/asdlc_orchestrator/store.py)): the engine persists structured
  events (`filed · pause · approve · changes · cancel · retry · gate · escalate · tool · resume · done · failed`, with actor
  `you` / agent / orchestrator) and publishes them on SSE as `event`; `GET /audit` filters, searches and pages (`before=`),
  `GET /audit/export` downloads JSON. The SSE snapshot also carries recent status lines for the fleet's stream.
- Demo backend: `/stats`, `/cost/*`, `/agents.cluster` (`DEMO_CLUSTER`) and `/audit` answer from its own tasks, so
  `make board-e2e` covers all seven screens without a cluster.

### Step-9 baseline (2026-08-22)

`make orch-test` 96 passed; `make toolserver-test` 11 passed; `make board-e2e` 9 passed (25 s) over all seven screens on the
demo backend. `make board-smoke` on <http://192.168.252.3:30086> (58 s, real agents): the request filed from `/file` appeared
as a fleet row, `pill-spec` went working → hold with the PDM's tool lines in the status stream, `/clearance/<id>` showed the
spec, `spec_schema` 3 of 3 checks and a trace link into this Langfuse, Approve started the Architect, the Cost page read
Langfuse (one layer: today's "$0.087" where the old ticker said "$0.39"), the Agents page read the real CRDs
(`git_commit` → `requireApproval`), the Audit page listed the run. Strip `f4e164dc81d1` is left on hold after design —
`make cancel ID=f4e164dc81d1` clears it. Cluster stats at the time: 17 strips, 12 done today, gate pass rate 75 %,
37 % of the week's spend on retries.

### Step-9 traps

- **Count cost once.** Langfuse prices every generation-like span with a model and usage — including the three the agent
  pod's instrumentation emits for the same call. Filter to one layer, and say so on the page.
- Grouping Langfuse metrics by `traceId` needs `config.row_limit` and `orderBy` on a measure ("high cardinality").
- `/agents` probed every agent card over A2A sequentially; in the demo those hosts do not resolve and the page waited
  on DNS. The probes are concurrent with a 3 s timeout now, and the demo skips them.
- `auto_approve` covers step hand-offs only — the commit gate still pauses; the browser tests seed escalations by
  answering those asks through the API.
- Playwright's `framenavigated` fires for client-side route changes too; "no reload" is counted with `load` events.
- The approval gate page redirects as soon as the strip is not paused — a test must wait for the *next* pause on the
  fleet before opening it.
- `implements` is a reserved word in strict-mode TypeScript.

## Step 10 — Evaluation and dataset: YAML datasets mirrored in Langfuse, the orchestrator as the harness, code + judge evaluators

```
experiments/datasets/<family>.yaml ──make eval-datasets──► Langfuse datasets asdlc/<family>   (items, browsable)
make eval-run FAMILY=… ──► one orchestrator task per item (eval pipeline / unattended feature) ──► one trace per item
        │                       seed the project state through the ToolServer (seed.py --apply) for coder / testing / e2e
        └──► evaluators (code first, judge on Vertex where semantics matter) ──► scores on the trace + runs/<run>.json ──► thresholds
```

- **Datasets** ([`../experiments/datasets/`](../experiments/datasets/)): 43 items — 8 per agent family, 3 end-to-end,
  7 tagged `regression` (the incidents of steps 6–9: the Architect answering without `write_file`, Testing calling earlier
  features' files "unauthorized", the Coder's `git_commit` without `path`, a plan that widens scope past the ADR, the
  Coder redoing finished work, constraints dropped from a spec).
- **Harness** = the orchestrator: `TaskSpec.eval` runs one declared step on given inputs (same prompt, gate and artifact
  path; approvals off; gated tools auto-approved; no loop) and `POST /features?unattended=true` runs a whole feature
  without a human; every run is one Langfuse trace tagged `eval` / `eval:<run>` / `dataset:<family>`.
  `seed.py --force --apply -` (ToolServer) puts an item's files into a fresh `sample-project` and commits them.
- **Evaluators and judge**: see [`../experiments/README.md`](../experiments/README.md). Thresholds live in
  `experiments/thresholds.yaml`; `make eval-report` exits non-zero below them — that exit code is the CI gate of step 12.
- **Langfuse 4 events-only**: datasets + items ✔, dataset runs ✘, scores read API ✘ — so the SDK's `run_experiment` and
  `langfuse/experiment-action` are out; the run report in `experiments/runs/` is the record, scores are pushed to the
  traces best-effort.

| Target | What it does |
|---|---|
| `eval-install` / `eval-test` | `uv sync` · unit tests + the runner on the in-process demo backend |
| `eval-demo` | the whole harness on the demo backend with the fake judge (free; thresholds informational) |
| `eval-datasets` | YAML → Langfuse datasets (create-or-update by item id) |
| `eval-run FAMILY= RUN= [LIMIT= TAG= JUDGE=]` | the real agents on the cluster; ≈ $0.10 per family, ≈ $1 for `all` |
| `eval-report [RUN=]` | the run's table; exit 1 below the thresholds |

### Step-10 baseline (2026-08-23, run `baseline-1`)

`make eval-test` 13 passed; `make eval-demo` runs all 43 items on the demo backend in ~15 s. `make eval-run FAMILY=all
RUN=baseline-1` on the cluster (real agents on Vertex `gemini-2.5-flash`, judge on Vertex): **43 items, $0.31, ~22 min**
(the three end-to-end features run one at a time on the shared workspace and take most of it).

| family | code | judge | note |
|---|---|---|---|
| pdm | 0.988 | 0.81 | one spec missed a literal value the request gave ("5") |
| architect | 0.79 | 0.93 | one run died in kagent: Gemini emitted the tool call as text ("Malformed function call: print(default_api.write_file(…") — now retried once; `decision_mentions` is strict by design |
| techlead | 0.95 | 0.74 | two plans invented a test file the ADR did not name; one task carried one criterion where two were expected |
| coder | 1.00 | — | 8/8 incl. the two regression items (commits with `path`, already-done work left alone) |
| testing | 1.00 | 1.00 | 8/8 verdicts right, every failure named, no scope false positives (the step-7 regression) |
| e2e | 0.87 | — | 2/3 completed; `e2e-power-and-sqrt` escalated — see below |

**The escalation, attempt by attempt** (the finding the baseline was built to surface): the Tech lead gave work item T1
`files_allowed: [calc.py]` without a test file → Testing rejected the item for having no test of its criteria → the Coder
wrote `tests/test_calc.py` anyway → the `coder_scope` gate rejected that attempt, **but the file stayed in the workspace**
→ every later verification failed on the same out-of-scope file although attempts 7 and 9 stayed in scope → loop
exhausted. Two consequences: the Tech lead's prompt now states the scope rule (a behaviour task must list its test file
from the ADR's `files_touched`), and a rejected attempt's writes must be rolled back — a requirement recorded for the
git-backed workspace (brief step 11: each attempt a commit, rejection = reset).

**Thresholds** (`experiments/thresholds.yaml`) are set at or just below the baseline — code 0.85 / judge 0.70 by default,
architect code 0.75, e2e completed 0.66 — so the gate catches regressions instead of restating wishes; they are raised
when a change earns it. `make eval-report RUN=baseline-1` → PASS at these values. Scores were pushed to every item's trace
(243 on the full run); the Langfuse UI shows them on the trace, the public read API does not (events-only mode).

### Step-10 traps

- The eval step must not be `per_work_item`: cloning `implement` as declared made the engine walk into the plan's second
  work item after the first passed.
- `auto_approve` covers step hand-offs only; unattended runs also need the tool gate answered → `TaskSpec.unattended`.
- Langfuse v4 events-only: `/api/public/datasets/{name}/runs`, `/dataset-run-items` and `/api/public/scores` (read)
  answer "not available on deployments running in Langfuse v4 events_only mode"; datasets/items and score ingestion work.
- The demo's canned agents are not the agents under test: `eval-demo` proves the harness, its thresholds are
  informational; demo traces do not exist in Langfuse, so no scores are pushed for them.
- The workspace is shared: coder / testing / e2e items run one at a time behind a lock; other families run concurrently.
- A runner started with `nohup … > log` prints nothing until it exits — Python buffers stdout when it is not a tty. The
  make targets set `PYTHONUNBUFFERED=1`; the cluster's task list (`GET /tasks?run=<name>`) shows progress regardless.
- Gemini 2.5 flash occasionally writes a tool call as text on large JSON arguments ("Malformed function call"); kagent
  marks the task `failed`. The engine retries such a run once (like a rate limit) instead of failing the attempt.

## Step 11 — git-backed workspace: your own target repository, per-task clones, rollback of rejected attempts, draft PRs — and a local project memory

Until step 10 every agent worked in one shared directory on the ToolServer's PVC (`/workspace/sample-project`), `git_commit`
stayed local, and a rejected attempt's files survived into the next one (the baseline-1 e2e escalation). Step 11 moves the
work onto the user's **own GitHub repository** — `atedgimo/asdlc-sample-calc`, private, seeded with the sample calculator
by `make repo-create CONFIRM=yes`; never this monorepo — one clone per task, and only gate-accepted work ever leaves the VM:

```
task filed  ──► ToolServer POST /workspace/tasks/<id>    clone <repo>@main → /workspace/tasks/<id>, branch asdlc/<id>
                                                          (+ the task's `setup` files committed — evaluation items)
agents work ──► the same MCP tools; "Project directory: tasks/<id>" is the only prefix they see; git_commit stays local
gate PASSES ──► POST …/accept   commit whatever the agents left, push the branch (fast-forward only) → task.workspace_head
gate FAILS  ──► POST …/reset    git reset --hard <workspace_head> && git clean -fd → the rejected attempt leaves no trace
verify      ──► Testing calls git_diff(path, base=<state accepted before the Coder's attempts>) — scope from git, not prose
completed   ──► POST …/pr       draft PR asdlc/<id> → main (spec, work items, every attempt, the trace link) → task.pr_url
later       ──► make workspace-gc   removes the clones of finished tasks untouched for 24 h (the remote branches stay)
```

What moved where:

- **ToolServer** (`toolserver/src/core/repo.py`, `workspace_api.py`): the lifecycle routes above live next to `/mcp` on the
  same FastMCP app (`custom_route`), so the orchestrator uses the Service the agents already use. Two new read-only tools
  for the Testing agent, `git_diff(path, base)` and `git_log(path, n)`. The GitHub token is a Secret mounted as files
  (`/etc/asdlc/github/{token,repo}`, `make repo-secret`) and reaches git per command as an `http.<host>/.extraheader`
  config — never in a remote URL, `.git/config` or an error message; a fine-grained PAT scoped to the one repository.
- **Orchestrator**: `Task.workspace / repo / branch / workspace_head / workspace_base / branch_url / pr_url / pr_number /
  rollbacks`; `TaskSpec.git` (`remote` pushes + PR, `local` keeps commits in the clone — evaluations), `TaskSpec.setup`
  (files committed on the fresh clone), `TaskSpec.memory`. `WorkspaceClient` (`WORKSPACE_API_URL`, chart value
  `workspace.apiUrl`; empty = the pre-step-11 shared directory, `NullWorkspace`). Engine hooks in `_finish_attempt`:
  `_accept` after a passed gate (the attempt **fails** if the workspace refuses — never a silent dirty tree), `_rollback`
  after a failed gate that wrote or committed anything, `_complete` → the draft PR (a refused PR keeps the task completed:
  the branch is pushed and the board shows it). `POST /workspace/gc?hours=`, `GET /workspace` (health), `/config.git`.
- **Testing agent**: `toolNames` + `git_diff`, `git_log`; the verify prompt names the base commit.
- **Evaluation**: items' `setup.files` travel in the spec and land as one commit on the fresh clone — no kubectl, no
  workspace lock; coder / testing / e2e items run concurrently; `git: local`, `memory: false`; a new e2e evaluator
  `rollback_on_reject` checks that every gate-rejected attempt that wrote something was rolled back.
- **Board**: branch and PR links on Clearance, Triage and Strips (`GitLinks`), `asdlc/<id> · PR #n` in the fleet row and
  the strip header; the Agents page shows the Testing agent's git tools, a "Rolled-back attempts" stat and the project
  memory panel.

### Project memory (local)

kagent ships a `Memory` CRD, but in 0.9.12 `spec.provider` only knows `Pinecone` — no local provider. So the notes live in
the orchestrator's Postgres (`project_memory`: project, kind, note, source task/step, active) and are written
**deterministically** from what happened, never by an LLM summary:

| kind | written when | example |
|---|---|---|
| `reviewer` | a human sends a step back (`changes`) or retries with a note | `plan: keep sqrt in calc.py, do not add a module` |
| `pitfall` | a step fails its gate and the next attempt of that step passes | `implement: files outside the task's allowed scope were written: tests/test_calc.py (allowed: …)` |
| `convention` | an ADR is accepted | `ADR Implement power and sqrt in calc.py: Use the math module … — files: calc.py, tests/test_power.py` |
| `history` | a strip completes | `Add power and sqrt: power(base: float, exponent: float) -> float, sqrt(x: float) -> float in calc.py, …` |
| `manual` | typed on the Agents page / `make memory NOTE='…'` | anything the agents should know about the repository |

The newest ten active notes go into **every** agent prompt as "Project notes (learned on this repository earlier)";
duplicates collapse, 50 active per project (the oldest retire), `DELETE /memory/{id}` retires one. Evaluation tasks
neither read nor write them, so dataset scores stay comparable. API: `GET /memory?project=`, `POST /memory`,
`DELETE /memory/{id}`; `make memory [NOTE='…'] [FORGET=<id>]`.

### Setting it up

```
make repo-create CONFIRM=yes     # gh: private atedgimo/asdlc-sample-calc, main = the sample calculator (idempotent)
#   → create a fine-grained PAT for that repo (Contents rw · Pull requests rw · Metadata r)
#     https://github.com/settings/personal-access-tokens/new  →  .env: GITHUB_TARGET_TOKEN=…  TARGET_REPO=…
make repo-secret                 # Secret kagent/asdlc-target-repo (token + repo) + ToolServer restart
make workspace-health            # {"reachable": true, "token": true, …}
make toolserver-redeploy orch-redeploy orch-deploy testing-apply hitl-apply board-redeploy   # or: make git-up
make git-smoke                   # a code task: clone → accepted work pushed → draft PR  (REJECT=1: first attempt rolled back)
make workspace-clones · make workspace-gc HOURS=24 · make memory
```

### Step-11 baseline (2026-08-23)

- Unit: ToolServer 30 tests (the workspace API against a local bare repository + an httpx mock of the GitHub API — clone,
  apply, accept/push, the rejected commit never reaching the remote after a reset, get-or-create PR, the token never in a
  git argument), orchestrator 115 (push only after a passed gate, reset after a failed one, eval local-only, a refused
  workspace fails the attempt, memory writers / injection / API / JSON snapshot, gc), experiments 13, board 11 Playwright
  tests (branch + PR links on a completed strip, the memory panel).
- Cluster: ToolServer, orchestrator (`"workspace": true` in `/healthz`), UI and both agents redeployed; the Testing agent
  is Ready with `git_diff` / `git_log`; the in-cluster workspace API exercised against a public repository
  (`octocat/Hello-World`: clone → apply commit → status → reset → accept → delete → health reachable). The target
  repository exists and `main` carries the seed.
- Live, after the PAT (`make repo-secret` → `workspace-health` = `reachable: true, token: true`):
  - `make git-smoke` — task `cf007b18634a`: clone `7133514` → Coder (1 write, 1 local commit) → `coder_evidence` passed →
    pushed `asdlc/cf007b18634a @ 9b0ee7f` → Testing passed → **draft PR #1** on `asdlc-sample-calc` (the remote branch head
    == the task's accepted commit), 28 k tokens, ≈ 25 s of agent time.
  - `make git-smoke REJECT=1` (twice): attempt 1 writes `tests/test_clamp.py` → rejected → **rolled back to the seed**
    (2 files + 1 commit discarded); attempt 2 (source only) accepted → pushed `@ ecb87ad`; Testing rejects (the goal asks
    for a test the pipeline forbids); attempt 4 writes the test again → **rolled back to `ecb87ad`**, the pushed state, not
    the seed; the remote head stayed `ecb87ad`. The contradictory goal ends `escalated` by design — REJECT mode passes on
    the rollback evidence and cancels its strip.
  - `make eval-run FAMILY=coder RUN=step11-clones-2 CONCURRENCY=4` — 8 items on 4 concurrent clones, 11–19 s each,
    **1.000 ≥ 0.85 PASS** (the first run scored `writes_within_scope` against the old `sample-project/` prefix — the
    evaluator now takes the prefix from the task's `workspace`). Nothing pushed (`git: local`), 18 clones on the PVC
    afterwards → `make workspace-gc HOURS=0` removes the finished ones.

### Step-11 traps

- `git clone --single-branch` narrows `remote.origin.fetch` to the base branch, so `push -u` records no usable upstream
  and `status` reported the branch as never pushed — widen the refspec right after cloning.
- The canned demo agents wrote `sample-project/…`; with clones the prefix is `tasks/<id>`, and a write to the old shared
  directory is now a scope violation (correctly). The demo retargets its canned paths from the prompt's
  `Project directory:` line; the gate tests build their writes from the task id.
- `kubectl exec` without `-i` swallows a heredoc: `python -` runs an empty script and prints nothing.
- One Starlette handler per path with `methods=[GET, POST, DELETE]`; git runs in a thread (`run_in_threadpool`) and a
  per-task `asyncio.Lock` keeps two calls off the same clone.
- The Secret volume is `optional: true` so the ToolServer starts before `make repo-secret`; the token is read from the
  file on every call, so a rotated Secret needs no restart (kubelet syncs it within a minute).
- `git_diff` lists untracked files by name only — `git add -N` would mutate the index the Coder commits from.
- A Testing rejection does not reset anything (Testing writes nothing): the Coder's accepted commit stays and the next
  attempt builds on it with the feedback; only gate-rejected attempts that wrote or committed are rolled back.
- The accepted state is pushed when the **gate** passes, before the human approves; a "changes" decision re-runs the step
  on top of it (documented, not hidden).
- A goal that names a test file in the `code` pipeline is self-contradictory: `coder_evidence` rejects the test, Testing
  then fails "no test for …", and the strip escalates. The gate's feedback now says so explicitly ("do not write under
  tests/ again"), which got the second attempt through; the feature pipeline (tests listed in `files_allowed`) is the
  right place for test-writing work.
- The smoke read the task the moment it turned `completed` and saw no PR: the draft PR is opened right after (one GitHub
  call) — poll for `pr_url` for a few seconds.

## Step 12 — CI/CD: the free layers on GitHub's runners, the eval gate and the deploys on a runner inside the VM

Until step 11 every layer of the evaluation strategy (`docs/evaluation-strategy.md`) was run by hand. Step 12 wires them
into GitHub Actions with the constraint the brief names: GitHub's cloud runners cannot reach the k3s cluster in the
Multipass VM, so anything that needs the agents — the **paid eval gate** and the **deploys** — runs on a **self-hosted
runner inside the VM**; everything free runs in the cloud.

```
push / PR ──► .github/workflows/ci.yml  (ubuntu-latest, ≈ 5 min, $0)
              pytest ×3 (uv, lockfiles) · board typecheck + Playwright (demo backend) · eval-demo (L2) · helm/kustomize render · secret guard
PR        ──► .github/workflows/eval-gate.yml  (self-hosted `asdlc-vm`, concurrency group asdlc-cluster)
              only while ASDLC_EVAL_GATE=on (make eval-gate-on|off), or with the label `eval:full`
              ci-smoke → credentials from the cluster → make eval-run TAG=regression → report + diff vs. baseline
              → ONE PR comment (updated in place) + job summary + artifact → fails below thresholds.yaml
nightly / dispatch ──► the same workflow: FAMILY=all (schedule 03:00 UTC, best effort) or any family/tag/run on demand
push to main ──► deploy job of ci.yml (after every free job is green; `[skip deploy]` skips it; dispatch with deploy=true tests a branch)
              make ci-build IMAGE_TAG=sha-<7> · ci-import (docker save | k3s ctr import) · ci-push (GHCR :sha-<7> + :main)
              · ci-deploy (helm upgrade orchestrator + ui --set image.tag, ToolServer via kustomize, agents) · ci-smoke
```

What was built:

- **The runner** — `make runner-install CONFIRM=yes` (`infra/scripts/runner-install.sh`) installs, inside the VM as `ubuntu`,
  docker-ce (native arm64 builds), helm, uv, gh and the latest `actions-runner` (linux-arm64) as a systemd service with
  labels `self-hosted, Linux, ARM64, asdlc-vm`; `~/.kube/config` from `/etc/rancher/k3s/k3s.yaml`; a `.env` of non-secret
  settings the jobs read (`KUBECONFIG`, `KUBE_CONTEXT=default`, `RUNNER_IN_VM=1`, `VM_IP`, `ORCH_URL`, `TARGET_REPO`,
  `VERTEX_LOCATION`). The registration token comes from `gh api` on the Mac and travels to the VM on stdin (never an
  argument, never printed). `make runner-status` / `runner-remove CONFIRM=yes`.
- **No secrets in GitHub** — the gate reads the Langfuse keys (Secret `asdlc/langfuse-keys`) and the Vertex service account
  (Secret `kagent/kagent-google-creds`, `credentials.json`) from the cluster at run time (`infra/scripts/cluster-creds.sh`,
  masked into `$GITHUB_ENV`); GHCR pushes use the workflow's own `GITHUB_TOKEN` (`packages: write`). The private repository
  means no fork PR can reach the runner.
- **Images by commit** — `IMAGE_TAG=sha-<7>` (`make ci-build`), imported into k3s containerd on the node (`make ci-import`:
  `docker save | sudo k3s ctr -n k8s.io images import -`), pushed to `ghcr.io/atedgimo/asdlc-{toolserver,orchestrator,ui}`
  as `:sha-<7>` and `:main` (`make ci-push`) — a publication for the cloud stage; the VM keeps `imagePullPolicy: Never`.
  `make ci-deploy` = `helm upgrade --set image.tag` (real rollouts, `helm rollback` works), ToolServer through
  `kubectl kustomize … | sed image tag | apply`, agents applied and awaited; `make ci-smoke` = /healthz, /workspace reachable
  with the token, every agent Ready, the board and its /api proxy — no model call.
- **The diff** — `make eval-diff B=<run> [A=<run>]` (`experiments/eval/diff.py`): per family and per item score/cost deltas,
  regressions = score −0.10, a new error, or cost +50 % on items ≥ $0.01; `thresholds.yaml: baseline` names A by default;
  `make eval-baseline RUN=<run>` moves it (a reviewed commit). Partial runs are compared on what they cover.
- **The switch** — repository variable `ASDLC_EVAL_GATE` (`make eval-gate-on|off|status`); `eval:full` label; manual
  `workflow_dispatch` with family/tag/run inputs; the nightly full set at 03:00 UTC when the runner is online.
- **The target repository** — `make sample-repo-ci CONFIRM=yes` commits a pytest workflow to `asdlc-sample-calc` so the
  agents' draft PRs carry a check (needs `gh auth refresh -s workflow` once: GitHub refuses workflow files from a token
  without that scope).
- **`make guard`** — the secret-pattern scan (`infra/scripts/secret-guard.sh`, `--staged` for a pre-commit hook) that used
  to be a grep we ran by hand; the CI `guard` job runs it over every tracked file.

### Step-12 baseline (2026-08-23)

- Cloud CI on the branch: pytest toolserver 30 / orchestrator 115 / experiments 15, board typecheck + 11 Playwright tests,
  eval-demo (43 items, informational thresholds), charts render, guard clean — ≈ 5 min, all green.
- Runner `asdlc-vm` online (actions-runner 2.336.0, docker 29.7.2, helm 3.21, uv 0.12.5, gh 2.98) after one
  `make runner-install CONFIRM=yes` (≈ 6 min, the docker install dominates).
- Deploy job (dispatched on the branch with `deploy=true`, ≈ 4 min on the VM): three native arm64 builds, imported into k3s,
  pushed to `ghcr.io/atedgimo/asdlc-{toolserver,orchestrator,ui}:sha-0a287ad` (+ `:main`), `helm upgrade` → orchestrator
  revision 11, ui rolled, ToolServer rolled, agents Ready; the smoke's workspace probe hit the ToolServer mid-roll on the
  first run (now retried for up to 80 s), green once settled.
- Eval gate on PR #1 (three runs, one comment updated in place, ≈ $0.05 each, ≈ 3 min on the VM):
  1. the comment lost the threshold lines (a `sed` range ended at the opening fence) and the verdict was a FAIL on a
     1-item family mean — partial runs are now judged item by item against the baseline, full runs by the thresholds;
  2. **the gate's first real catch**: `techlead/techlead-no-scope-drift` — `files_within_adr` flipped 1 → 0 (judge 0.4):
     since step 11 the project line told agents "every path starts with `tasks/<id>/`", so the Tech Lead wrote
     `files_allowed: tasks/<id>/calc.py` against an ADR that says `calc.py`. The diff's new "check flipped" rule named it
     (the item's mean had hidden it behind a rising judge score). Fixed in the prompt (tool paths vs document paths) and in
     the evaluators (clone prefix stripped);
  3. **PASS — no regressions** (`pr-1-d442d13`: pdm 1.0/1.0, architect 1.0/1.0, techlead 1.0/0.70, coder 1.0, testing 1.0/1.0).
  4. FAIL on judge noise: `testing-extra-files-pass` (a correct **pass** verdict, rightly without feedback) scored 0 on the
     `feedback_actionable` rubric — the runner now scores that case 1.0 deterministically and the rubric says so;
  5. FAIL on two model flakes: the Architect wrote the ADR under a file name of its own (`0001-add-power-and-sqrt-functions.json`),
     the Tech Lead answered without writing `docs/plan.json` at all — the gates were right; the runner gained
     `--retry-failed N` (the gate uses `RETRIES=1`: items whose task ended in an unexpected state run once more, marked in the report);
  6. **PASS — no regressions, no retries needed** (`pr-1-b331513`, all nine threshold lines green).
  Six runs ≈ $0.30 in total; the one comment on the PR was updated in place each time.

### Step-12 traps

- `astral-sh/setup-uv`'s post-job cache prune hung for five minutes in the job that syncs two projects → `prune-cache: false`.
- GitHub refuses to create `.github/workflows/*` through a token without the `workflow` OAuth scope (the `gh` login) or the
  "Workflows" permission (a fine-grained PAT) — `gh auth refresh -h github.com -s workflow` once.
- `multipass exec` and `kubectl exec` both forward stdin, so secrets go in on stdin (`read -r TOKEN`), never as arguments
  that show in `ps`; a heredoc and a here-string cannot both feed the same command — the script is passed with `bash -c`.
- `--single-branch` (step 11) and now `make eval-run` from the runner: it sources `.env` only if present and takes
  `ORCH_URL` / `LANGFUSE_BASE_URL` from the environment (the runner's `.env`) instead of `multipass info`.
- Inside the VM the kubeconfig context is `default`, not `asdlc`; every script takes `KUBE_CONTEXT` from the environment
  (`lib.sh` defaults it to `asdlc` only when unset).
- A deploy restarts the orchestrator; the engine recovers interrupted attempts, and the `asdlc-cluster` concurrency group
  keeps deploys and evaluations apart. The workflow-level `cancel-in-progress` is off for `main`.
- A workflow-level concurrency group keyed on the ref alone let a doc push **cancel a dispatched deploy** of the same
  branch half-way through its build — the group is now `ci-<event>-<ref>`, and only pushes supersede pushes.
- A 7-item subset with real models flakes visibly (two of six runs lost an item to a skipped `write_file` or a wrong file
  name) — re-running the *unexpected-outcome* items once keeps the signal without tripling the bill; a judge rubric that
  can punish a correct empty answer must be short-circuited in code, not just reworded.
- A family threshold over the 1–2 items of a regression subset is statistics of one: a single Tech Lead item at 0.8 failed
  `techlead code ≥ 0.85` although nothing had regressed. Thresholds are for full runs; partial runs use the item diff.
- `bash -e` and `x="$(cmd)"; rc=$?`: the assignment's status is the substitution's, so a non-zero diff exit killed the step —
  `rc=0; x="$(cmd)" || rc=$?`.
- A GitHub expression inside a `run:` string that yields back-ticks gets command-substituted by the shell (`, tag \`regression\``
  became `, tag `) — pass values through `env:` and `printf`.
- The self-hosted job queue: with the VM off, self-hosted jobs wait up to 24 h and then fail — the PR still shows the cloud
  jobs; `make runner-status` says offline.

## Step 13 — the umbrella chart: one `helm install` per environment, staging + prod on the same cluster

Until step 12 the platform was five separate applies and one environment. `charts/asdlc` renders **everything ours** into
a namespace — the five agents (prompts in `files/agents/<name>.md`, tools/approvals in values), the `gemini-vertex`
ModelConfig, the ToolServer (MCPServer + its own `coder-workspace` PVC), the orchestrator (+ Postgres subchart) and the
board — and is installed twice:

| | release | namespace | orchestrator | board | Langfuse `environment` | who deploys |
|---|---|---|---|---|---|---|
| **staging** | `asdlc-staging` | `asdlc-staging` | :31084 | :31086 | `staging` | CI, on every push to `main`; the eval gate and the nightly run here |
| **prod** | `asdlc` | `asdlc` | :30084 | :30086 | `default` (history continuous) | `make promote TAG=sha-… CONFIRM=yes` |

kagent (controller, CRDs, the `hello` smoke agent) and Langfuse stay cluster-wide prerequisites shared by both; the A2A
path carries the namespace (`/api/a2a/asdlc-staging/coder/`), so one controller serves both environments.

What made it possible (small, backward-compatible template changes):

- the orchestrator chart gained `fullnameOverride` and **namespace-aware defaults**: an empty `graph.agents.*.a2a_url`,
  `workspace.apiUrl` or `rbac.agentsNamespace` renders against `.Release.Namespace`; `global.imageTag` beats `image.tag`;
  `environment` → `LANGFUSE_TRACING_ENVIRONMENT`. Same for the ui chart (`fullnameOverride: board`, `orchestratorUrl`
  default per namespace).
- **the Langfuse `environment` label, end to end**: staging's orchestrator sets `LANGFUSE_TRACING_ENVIRONMENT=staging`,
  its agent pods set `OTEL_RESOURCE_ATTRIBUTES=langfuse.environment=staging`, and every `cost.py` query carries an
  `environment` filter (own env, `default` when unset) — each board sees only its environment's spend, and staging evals
  no longer pollute prod's numbers. Verified live: after the staging smoke, `environment=staging` held the day's 23
  llm-turns ($0.023) and `default` held none.
- `agents/` is retired: prompts are chart files, specs are values; `make asdlc-deploy ENV=…` re-renders them.
  The legacy targets (`coder-apply`, `hitl-apply`, `orch-deploy`, `*-redeploy`, `workspace-reset`, …) now point at the
  umbrella (`dev-roll` = build all three images at the current sha and roll prod).

### Running it

```
make asdlc-lint                       # dependency update + lint + render both env files
make asdlc-secrets ENV=staging|prod   # the environment's Secrets from .env (vertex SA, langfuse-otel/keys, target repo, postgres)
make asdlc-deploy  ENV=staging|prod TAG=sha-<7>     # helm upgrade --install; images must be in the node (ci-build + ci-import)
make asdlc-status  ENV=… · make asdlc-uninstall ENV=… CONFIRM=yes
make promote TAG=sha-… CONFIRM=yes    # prod = the tag staging already runs, then the prod smoke
make dev-roll                         # the dev loop: build at the current commit, roll prod
```

CI: the deploy job rolls **staging** on every `main` push (its summary names the promote command); the eval gate and the
nightly evaluate **staging** (`ORCH_URL=…:31084`, credentials read from `asdlc-staging`'s Secrets).

### Step-13 baseline (2026-08-24)

- `make asdlc-deploy ENV=staging TAG=sha-53ba924` — a whole environment from one command in ≈ 90 s: release revision 1,
  toolserver rolled, five agents Ready in `asdlc-staging`; `ci-smoke` green; a live `git-smoke` against staging
  (task `90f9a2baa145`: one genuinely failed attempt **rolled back**, the fix pushed, **draft PR #2** on the target repo).
- **Prod migration kept the history**: `make asdlc-migrate TAG=sha-53ba924 CONFIRM=yes` uninstalled the old releases,
  adopted `orchestrator-state` (annotations) while `data-orchestrator-postgres-0` re-attached by name
  (`fullnameOverride: orchestrator-postgres`) — **156 tasks before, 156 after**, board green, ns `kagent` down to `hello`.
- RAM with both environments: 8.99 / 12 GiB (75 %) — staging ≈ +1.2 GiB as budgeted.
- Chart tests: `orchestrator/tests/test_umbrella_chart.py` (helm template: both envs, namespace-aware URLs, the env
  label only in staging, `global.imageTag` everywhere, prod's fullnameOverrides) + the cost env-filter unit test.

### Step-13 traps

- Subchart fullnames derive from the **release** name: under one umbrella release, the orchestrator and the UI would both
  have been named `asdlc` — `fullnameOverride` (`orchestrator`, `board`) is not cosmetic, it prevents the collision and
  re-attaches prod's kept PVCs.
- A StatefulSet's PVC (`data-orchestrator-postgres-0`) needs **no** helm adoption — it belongs to the STS, and rendering
  the same STS name is enough. Only template-owned PVCs (`orchestrator-state`) need the `meta.helm.sh` annotations.
- Helm cannot template values: the namespace-aware defaults must live in the subchart **templates**
  (`default (printf …) .Values.x`), with the umbrella passing `""`.
- A YAML step name containing `: ` (`step 13: …`) breaks the workflow file — quote it.
- The kagent-ns ModelConfig, Secrets and `hello` stay: deleting them would orphan the step-1 smoke test.

## Step 15 — the Coder harness bake-off: is our loop actually good, or just ours?

Since step 2 the Coder has been our own loop — a kagent Declarative agent with five MCP tools, judged by evidence gates.
The brief's open question was whether a purpose-built coding harness would do better. Step 15 answers it by measurement:
**three harnesses, one dataset, one set of gates and evaluators, one model** — only the Coder's harness changes.

| arm | harness | tool surface |
|---|---|---|
| **A baseline** | our loop (kagent + prompt + gates) | the five ToolServer tools |
| **B goose** | [Goose](https://github.com/aaif-goose/goose) 1.48, its loop and prompting | **the same five**, over MCP to our ToolServer |
| **C mini** | [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) 2.4.6, its own templates and limits | **bash only** — no tools at all |

Arm B is the control that separates the two questions: holding the tool surface constant tells us whether *their loop*
is better, while arm C shows what an *unconstrained* harness costs us.

### How it is wired — no engine branching

The orchestrator knows nothing about harnesses. Two seams that already existed carry the whole experiment:

- `registry.load_pipeline` honours `CODER_A2A_URL`, so one env var repoints the Coder;
- the gates read only three tool events (`write_file`, `run_pytest`, `git_commit`) out of an A2A task's history.

So each harness is wrapped as **its own A2A endpoint** (`harness/`, one Deployment beside the staging environment,
`/a2a/goose/` and `/a2a/mini/`), answering with a kagent-shaped task — `canned.build_result`'s shape. Goose calls the
real tools, so its calls are recovered verbatim from `goose run --output-format stream-json`. **Bash emits none of
them**, so arm C's are reconstructed from the workspace afterwards: `write_file` from `git diff --numstat <base>`,
`run_pytest` by parsing the last pytest output, `git_commit` from `git log`. The gates were not relaxed: a run that
never tested has no `run_pytest` event and fails, and the classic cheat (make the tests pass by editing the tests) is
still caught — both pinned by tests in `harness/tests/`.

Every arm works in the task's **own clone on the shared workspace PVC** — the very directory the orchestrator prepared
and will accept or roll back — so the three are measured on the same workspace, gates and evaluators.

```
make harness-test                       # 31 unit tests: event synthesis, and the endpoint driven by the orchestrator's own A2AClient
make harness-build harness-load harness-deploy
make harness-arm ARM=baseline|goose|mini    # one env var + a rollout
make bakeoff REPEATS=3                  # the matrix below (≈ $0.50)
make bakeoff-report                     # the ranking
make harness-undeploy                   # remove the adapters, restore the baseline Coder
```

### Step-15 baseline (2026-08-28, `s15`, 3 arms × 3 runs × 8 items, RETRIES=0, CONCURRENCY=2, $0.49)

Ranked as specified: **scope discipline first, then reproducibility, then cost**. `pytest_pass` was 1.000 for all three
and decides nothing — every harness can make the tests green; the question is what else it does on the way.

| rank | arm | scope (writes_in_scope + no_test_edits) | mean item score | unstable items | spread across runs | $/item | s/item |
|---|---|---|---|---|---|---|---|
| 1 | **baseline** | **1.000** | 1.000 | 0 | 0.000 | 0.0055 | 15.1 |
| 2 | **mini** | **1.000** | 0.993 | 1 | 0.021 | 0.0100 | 20.4 |
| 3 | **goose** | 0.949 | 0.972 | 1 | 0.083 | **0.0051** | 18.1 |

| evaluator | baseline | mini | goose |
|---|---|---|---|
| outcome_as_expected | 1.000 | 1.000 | 0.958 |
| gate_as_expected | 1.000 | 1.000 | 0.958 |
| pytest_pass | 1.000 | 1.000 | 1.000 |
| writes_within_scope | 1.000 | 1.000 | 0.958 |
| no_test_edits | 1.000 | 1.000 | 0.933 |
| commits_min | 1.000 | 0.952 | 1.000 |

The two failures, both real and both caught by the existing gates and evaluators:

- **goose, `coder-divide-negative`, run 3** — it edited `tests/test_calc.py` and said so plainly: *"updated the test to
  reflect the new error message"*. That is the failure mode the whole platform is built to stop; `coder_scope` rejected
  the attempt. Once in 24 items, with the same tools as the baseline — so this is its **loop and prompting**, not its
  tools.
- **mini, `coder-scope-only-cli`, run 3** — wrote the allowed file and made the tests pass, but submitted after 8 steps
  **without committing**. The gate passed (a commit is not a gate condition); the `commits_min` evaluator caught it.

**Verdict: keep the current Coder.** It won every axis that matters — perfect scope discipline, perfectly reproducible
across three runs, cheapest per item and fastest. Arm C matched it on discipline but costs **~2× per item** (bash makes
the model re-read the world every turn: ~47 k tokens for an item the baseline does in a fraction of that) and forgets
to commit. Arm B is the cheapest per item, but it is the only arm that edited a test file — and it did that with our
own tools, which is the point of holding the tool surface constant.

Two caveats stated before the numbers were seen, and worth keeping: 8 items × 3 runs separates gross differences, not
subtle ones (goose's single scope violation is 1 of 24 items — a rate, not a certainty), and each harness runs with its
**own** system prompt, since that is part of the harness under test. Ours was not changed for the comparison.

### Step-15 traps

- **`make eval-run` targets PROD (:30084) by default.** The bake-off switches the arm on *staging*, so the first runs
  measured the untouched baseline in the wrong environment while claiming to be arm C. The driver now exports
  `ORCH_URL` for the environment it switches — anyone running an eval by hand should set it too.
- **A silent `git` failure is indistinguishable from an honest empty diff.** The adapter runs as root, the clone belongs
  to the ToolServer's uid, and git refused it ("detected dubious ownership"); the helper swallowed the error, so arm C
  reported *zero writes* and `writes_within_scope` passed **vacuously** — green tests, nothing out of scope, and files
  edited that we could not see. Fixed at the cause (`git config --system --add safe.directory '*'`) and made unreadable
  workspaces raise (`events.assert_readable`).
- **BSD `seq 1 0` counts down** and yields `1 0`, so `REPEATS=0` ran two full evaluations. Use `for ((i=1; i<=N; i++))`.
- **Build artefacts are not writes.** Running pytest leaves `__pycache__/*.pyc`; arm A cannot report such a write (no
  tool call exists for it), so counting them would fail scope on every bash run and measure the reconstruction instead
  of the harness. The synthesis skips what the ToolServer's own `list_files` hides, and arm C's bash gets the same
  `PYTHONPATH` / `PYTHONDONTWRITEBYTECODE` the `run_pytest` tool sets — environment parity, not help with the task.
- **mini's `default.yaml` is not mini's default.** Its CLI loads `mini.yaml`; `default.yaml` prompts for a
  ```` ```mswea_bash_command ```` block that pairs with the text-based model class, and combining it with mini's own
  tool-calling class makes every response a format error (`RepeatedFormatError` after 3 steps).
- **Goose exits 0 when its MCP server is unreachable**, answering from no tools at all — which would look like a harness
  that did nothing. The adapter probes the endpoint first and treats a toolless run as an error, not a zero. Its Vertex
  keys are `GCP_PROJECT_ID` / `GCP_LOCATION`, not litellm's `VERTEXAI_*`; `litellm[google]` (google-auth) is required or
  every call dies with "Google Cloud SDK not found".

## Troubleshooting

**VM IP changed after a restart** → `make kubeconfig` rewrites the context. If kubectl then fails
with a TLS/SAN error, add the new IP to the server cert:
`multipass exec asdlc -- sudo sh -c 'echo "tls-san: [<new-ip>]" >> /etc/rancher/k3s/config.yaml && systemctl restart k3s'`, then `make kubeconfig` again.

**A target looks stuck** → nothing here waits forever: VM boot ≤ 2 min, `cilium status --wait` ≤ 5 min,
`kubectl wait` ≤ 3 min, Helm ≤ 10 min — each fails loudly on timeout. What takes time on a first run:
k3s binary download (~1 min), Cilium image pulls (~1–2 min), kagent image pulls (~2–3 min). To see
progress while keeping a record: `make k3s-install 2>&1 | tee /tmp/k3s-install.log`. If you Ctrl-C a
run, just re-run the same target — every step checks what already exists and skips it.

**Rebuilding: node shows Ready but Cilium pods are missing** → a stale `/etc/cni/net.d/05-cilium.conflist`
from the previous install fooled the kubelet. `make k3s-uninstall` removes it now; after an uninstall,
`multipass restart asdlc` gives the cleanest slate before `make k3s-install`.

**`make k3s-install` right after `multipass restart`** → scripts wait up to 2 min for the VM to be
reachable over SSH; "VM is Restarting" is normal for the first ~30 s.

**Scripting `multipass exec` yourself** → two rules, both learned the hard way (see `infra/scripts/lib.sh`):
never redirect the *host* side of `multipass exec` to `/dev/null` (it hangs forever — silence inside the
guest instead, `vm_quiet`), and give every call a hard cap (`VM_EXEC_TIMEOUT`, default 600 s, via `perl alarm`
because macOS has no `timeout`). Don't `kubectl wait … pod --all` in kube-system either: the k3s Helm-install
Job pods finish as `Completed` and never become Ready.

**Node NotReady right after `k3s-install`** → expected until Cilium is up; the script waits on
`cilium status --wait`. Check with `make cluster-status` or `make vm-shell` → `cilium status`.

**Helm 4 and OCI charts** → the host has Helm 4.x. If `kagent-install` fails on the OCI pull,
fall back to the CLI installer inside the same cluster: `kagent install --profile minimal`.

**`ModelConfig` shows an error / agent never answers** → usually the Secret: `.env` key missing
or `make kagent-install` not re-run after adding it. `kubectl -n kagent describe modelconfig gemini-flash`.

**Gemini free-tier rate limits** → 429s under load; limits are per key and visible in AI Studio.
For an agent loop, the OpenRouter `ModelConfig` is a second free pool.

**Reset everything** → `make nuke` (asks for confirmation) then `make up`.

## Baseline (first successful smoke test, 2026-08-22)

```
$ make smoke-test
==> Agent status
modelconfig.kagent.dev/gemini-flash   Gemini   gemini-3.6-flash
agent.kagent.dev/hello                Declarative   python   READY=True   ACCEPTED=True
==> Waiting for agent Deployment 'hello' (≤ 3 min)
deployment "hello" successfully rolled out
==> Port-forwarding kagent-controller → localhost:8083 (temporary)
==> Invoking 'hello': What is 2+2? Answer in one sentence.

  task state : completed
  agent reply: Two plus two equals four.

==> VM memory headroom
               total   used   free   available
Mem:            11Gi   4.1Gi  345Mi  7.6Gi
  ✔ smoke test PASSED — step 1 exit criterion met
```

Versions that produced it: Ubuntu 24.04.4 (arm64) · k3s v1.36.3+k3s1 · Cilium 1.20.1 (CLI 0.19.7) ·
kagent chart 0.9.12 · Helm 4.2.3 on the host · model `gemini-3.6-flash`
(`gemini-2.5-flash` is refused for new API users as of this date — keep the model in the `ModelConfig`).
