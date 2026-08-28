# Learning Project: ASDLC (Agentic SDLC) System on Kubernetes/kagent

## Goal
A self-learning project: build a full agentic SDLC system in order to hit and work through the real challenges of multi-agent orchestration, Kubernetes, observability, and CI/CD — not just a minimal script.

## The Agents (5, in a workflow)
1. **PDM** — takes a feature request → produces a spec: user stories, acceptance criteria, constraints
2. **Architect** — takes the spec → produces an ADR (Architecture Decision Record): options, tradeoffs, risk, interfaces/schemas
3. **Tech Lead** — breaks the ADR into concrete tasks, sets standards (coverage thresholds, scope limits), code-reviews the Coder's output
4. **Coder** — executes a concrete task within a deliberately constrained scope (narrow decision space)
5. **Testing** — generates/runs tests against the PDM's acceptance criteria and the Architect's ADR

## Orchestration
- A central **Orchestrator** holds state (task graph, where each item is) and invokes the relevant agent — agents don't call each other directly
- **Loop, not a linear pipeline**: Coder ↔ Testing — a Testing failure returns updated context to Coder for another attempt, not a stop
- **Hierarchical escalation**: after N consecutive failures on the same task → escalates to Tech Lead; if that also fails → PDM/human
- **HITL (Human-in-the-Loop)**: approval gates before certain actions, plus an explicit escalation stop point — not just a sync loop, also async: the orchestrator pauses, marks "awaiting approval" in the DB, the UI shows it, the user approves, the orchestrator continues

## Deterministic Quality Gates Between Agents
- PDM→Architect: spec conforms to a predefined JSON/Zod schema
- Architect→Tech Lead: ADR includes all required fields
- Tech Lead→Coder: task has a bounded scope + checkable acceptance criteria
- Coder→Testing: coverage threshold + lint/static analysis passes
- Testing→merge: measured against a golden set, not just a binary pass/fail

## Platform: kagent on Kubernetes
- Each agent = an `Agent` CRD (kubectl/GitOps workflow)
- A separate `ModelConfig` CRD decouples model choice from agent definition
- Orchestration between agents via the **A2A** (Agent-to-Agent) protocol — a declared relationship graph, not custom orchestration code
- Tools for agents (mainly Coder) via a minimal **MCP ToolServer**: `read_file`/`write_file`/`run_pytest`/`git_commit` — not the full Claude Agent SDK (that's BYO and non-native, overkill for simple tasks)
- Human-in-the-loop built into kagent: tool approval gates, cascading HITL
- Built-in OpenTelemetry tracing — the foundation for observability/evaluation

## Repo Structure — Single Monorepo
Git worktrees (see Workflow section below) require a single shared repo — hence a monorepo structure, not separate repos per component:
```
asdlc/
├── agents/{pdm,architect,tech-lead,coder,testing}/
├── orchestrator/
├── toolserver/
├── ui/
├── infra/{helm,k8s-manifests}/
├── experiments/          # Langfuse eval scripts
└── .github/workflows/
```
All components depend on each other in the early build stages, and the unifying Helm chart (step 10) reads Dockerfiles/manifests from the same tree — a monorepo is significantly simpler here.

## Workflow for Working with Claude Code
Hybrid — sequential for dependent stages, parallel for independent ones:
1. **One main session, plan mode**: feed it this brief, break it down into a detailed plan + shared contracts (spec/ADR/task schema, quality gates) before writing code
2. **Sequential for dependent stages**: kagent+ModelConfig → Coder+ToolServer → Langfuse tracing → basic Orchestrator — no point parallelizing, each stage depends on the previous one working; continue in the same session
3. **Parallel for independent stages**: once a basic orchestrator works, building the remaining 4 agents (PDM/Architect/Tech Lead/Testing) is nearly independent — use `/batch` (decomposes into up to 5-30 independent units, dispatches one background subagent per unit in an isolated git worktree) or an agent team
4. **Checklist before parallelizing**: is there a clean split by ownership? Tests per unit? A clear merge order? If 3+ answers are "no" — stay sequential
5. **Final merge session**: UI + CI/CD + the unifying Helm chart — depend on everything, back to sequential

## Coder Agent — Harness (BYO)
Unlike the other four, the Coder agent benefits from a dedicated coding harness (not just LLM+prompt) — a ready-made read/edit/run-tests/sandbox/git loop that doesn't need to be built from scratch.
- **Candidates evaluated**:
  - **Claude Agent SDK** (via a community BYO bridge like `barockok/claude-adk`, speaks A2A) — the most "native" to Claude, hooks/subagents, but depends on an unofficial bridge, not yet native in kagent
  - **mini-SWE-agent / SWE-agent** — the most transparent harness for research/extension/building a custom platform; the loop is fully visible, not a black box — **recommended starting point** given the goal of learning all the challenges
  - **OpenHands** — runs headless in CI, sandboxed (Docker), event-stream architecture, has an enterprise option for VPC/k8s; a good fit when something "more ready-made" with queue/identity management is wanted
  - **Goose** (Linux Foundation, vendor-neutral) — model-agnostic, supports scheduling/events (Recipes) for unattended runs
  - Ruled out: OpenCode (session-centric, not headless-native enough), Cline (IDE-centric), old SWE-agent/Roo Code (unmaintained)
- **Critical consideration**: the harness's own permission model (not just the prompt) determines how "constrained" the agent actually is within the scope the Tech Lead gives it — harnesses with ask-to-continue show significantly lower out-of-scope action rates than permissive harnesses
- **Wrapping for kagent**: the chosen harness is wrapped as our own MCP ToolServer/A2A endpoint — not relying on native integration (doesn't yet exist for any of the candidates)
- This choice is relevant **only to Coder** — the other four agents (PDM/Architect/Tech Lead/Testing) don't need a coding harness, just LLM+prompt+tools focused on their task

## ToolServer — Build with kmcp
- Instead of hand-writing a Dockerfile + Deployment/Service manifests for the Coder's MCP ToolServer, use **kmcp** — kagent's CLI + Kubernetes controller for MCP servers (the controller ships with kagent: `kmcp.enabled=true`)
- **Flow**: `kmcp init python` (FastMCP) or `kmcp init go` (MCP Go) scaffolds the project → implement `read_file` / `write_file` / `run_pytest` / `git_commit` as plain functions with type hints + docstrings (that *is* the tool schema) → `kmcp build` packages it as a container (no manual Dockerfile) → `kmcp deploy` creates the `MCPServer` CRD and the controller rolls out the Deployment + Service
- Supports stdio / HTTP / SSE transports; env vars (API keys, etc.) come from Kubernetes Secrets, not baked into the image; the same `MCPServer` YAML is committed under `infra/` so it stays a kubectl/GitOps workflow like the agents
- The Coder `Agent` CRD then references it: `tools: [{type: McpServer, mcpServer: {name, kind, toolNames: [...]}}]` — tool names are discovered by the controller and listed in the server's `status`; `requireApproval` on `write_file` is the hook for HITL later
- **Two directions of one protocol**: kmcp brings MCP tools *into* kagent; kagent also exposes every running agent *as* an MCP server on the control plane's `/mcp` endpoint (controller port 8083) — so IDEs, other agents or the orchestrator can call our agents as tools with the same client code
- What still gets hand-written: the tool functions themselves, the workspace volume the tools operate on, and the `Agent` CRD

## Model/Token Source
- Two options supported via `ModelConfig`: Anthropic directly (`Secret` with API key) or Google Vertex AI
- **Vertex AI**: requires enabling the Vertex AI API + Application Default Credentials (ADC) — a Service Account key file injected as a `Secret` (not Workload Identity, which is only available inside GCP). `ModelConfig` of type `AnthropicVertexAI` with `projectID`+`location`
- Recommended to start with Anthropic direct (fewer moving parts), move to Vertex later as a separate learning step

## Evaluation and Observability: Langfuse
- Tracing: `@observe`/`start_as_current_span` around every agent call — see the full loop in the UI (attempts, time, tokens)
- Datasets + Experiments: a dataset of simple coding tasks, evaluators run against it
- Two evaluator layers: **code evaluators** (deterministic, no LLM — pytest pass/fail, JSON valid) + **LLM-as-judge** (semantic — does the code match the spec's intent)
- **Important**: Langfuse **Cloud (free tier)** is recommended over self-hosted for the first stage — self-hosted requires Postgres+ClickHouse+Redis+S3, and ClickHouse alone needs ~3 nodes/2CPU/8GB each even at minimum. Self-hosting (single-replica, dev-mode) is worth doing as a separate learning chapter later, not as the default

## Evaluation and Dataset
The Langfuse section above names datasets and two evaluator layers; this is the concrete step.
- **What a dataset item is**: an input the pipeline (or one agent) receives plus the golden expectation for it. Three
  dataset families, because the agents have different contracts:
  - **Per-agent**: PDM — feature request → spec (golden: required stories/criteria present, constraints preserved);
    Architect — spec → ADR (golden: ≥2 options, the decision respects the constraints); Tech Lead — ADR → plan
    (golden: bounded work items with `files_allowed` + checkable criteria); Coder — one work item on a known
    project state → a change that makes the item's tests pass without leaving scope; Testing — a project with a
    planted bug → verdict `fail` naming it, and a clean project → `pass` (no false "unauthorized files")
  - **End-to-end**: a feature request on a known project state → the run completes within N loops, the final tests
    pass, cost and attempts stay under a budget
  - **Regression**: every real incident becomes an item (e.g. the Architect answering without `write_file`, Testing
    judging scope from the tree, the Coder ending without a final text) — the dataset grows from what actually broke
- **Evaluators**: **code evaluators** first (deterministic, no LLM — schema valid, gate passed, pytest result, writes
  within `files_allowed`, loops used, tokens/cost, seconds), then **LLM-as-judge** only where semantics matter (does
  the spec capture the request's intent, is the ADR's decision justified against the constraints, is
  `feedback_for_coder` actionable)
- **How it runs**: scripts under `experiments/` using the Langfuse Python SDK (`run_experiment` over a dataset, scores
  written back to Langfuse and compared between runs); against the orchestrator's **demo backend** (deterministic, no
  model — proves the harness) and against the cluster (real agents — proves the prompts). The scores and thresholds are
  what the CI/CD eval gate enforces later
- **Open questions**: how many items make a representative set (start small: ~10 per agent family, ~3 end-to-end);
  what the golden output is for a non-deterministic Coder (the item's tests are the oracle, not a golden diff); how to
  keep the dataset's project states reproducible (a git ref per item — see the next section)

## Git-Backed Workspace
Today the agents work on a PVC seeded from the sample project; `git_commit` commits locally and nothing leaves the VM,
so files from earlier features accumulate (Testing once flagged them as "unauthorized files created") and there is no PR.
- **Target**: each task starts by **cloning the target repo from GitHub** (a dedicated sample repo, not this monorepo)
  into a per-task working directory on a branch `asdlc/<task-id>`; **every change is pushed** — `git_commit` commits
  *and* pushes to that branch; Testing verifies the branch at the commit the Coder reports (clone/fetch, never a shared
  tree); when the task completes the orchestrator opens a **pull request** (or the branch is left pushed for a human);
  a rejected task deletes or keeps its branch by policy
- **Tools**: `git_clone` (or clone at task start by the orchestrator/ToolServer), `git_commit` with push, a read-only
  `git_diff`/`git_log` for Testing — so scope evidence comes from git, not from the prompt
- **Credentials**: a deploy key or fine-grained PAT scoped to the sample repo, in a Kubernetes Secret mounted into the
  ToolServer — never in an image or a prompt; `git_push` is a natural **HITL approval point** (kagent's
  `requireApproval`) when pushing to a protected branch
- **Why**: a real SDLC loop (branch → PR → review → CI on the PR), a clean reproducible start per task, and the inlet
  for the CI/CD step: the deploy pipeline can act on PRs the agents open
- **The target repository is the user's**: a new, dedicated GitHub repository provided by the user for the agents to
  work on (the sample calculator today, real projects later) — never this platform monorepo, so agent commits and PRs
  can never conflict with platform development
- **Where the checkout lives**: the ToolServer's PVC `/workspace` stays the working storage — one clone per task
  (`/workspace/<task-id>/`, branch `asdlc/<task-id>`) so concurrent tasks never share a tree; the remote is the source
  of truth and the PVC is a cache that can be wiped (`make workspace-reset` becomes "delete stale clones"). Per-task
  pods with an `emptyDir` are the later, fully isolated variant
- **Agent memory** (kagent ships a `Memory` CRD, `memories.kagent.dev`): consider giving agents memory across tasks —
  the Coder remembering a project's conventions, the PDM a product's vocabulary, the Testing agent known flaky tests.
  Decide what is remembered, where it lives (kagent Memory provider vs. our Postgres), and how it is scoped (per
  project). Caveat: memory makes runs path-dependent — evaluation items (step 10) must run with memory off or from a
  fixed snapshot, otherwise the dataset scores stop being comparable
- **Rollback of rejected attempts** (required — found by the step-10 baseline): when a gate rejects an attempt, its
  writes must not survive into the next one. Today an out-of-scope file written by a rejected Coder attempt stays in the
  workspace and every later verification fails on it until the loop is exhausted. With a git-backed workspace each attempt
  is a commit on the task branch and a rejection is a `reset --hard` to the last accepted commit; Testing then verifies
  exactly the accepted state
- **Decisions to make**: one branch per task vs. per work item; squash on completion; what the dataset step stores as
  a project state (a git ref); whether Testing gets its own clone (isolation) or fetches into the Coder's; memory on or
  off per pipeline
- **Decided and built (step 11, 2026-08-23)**: the target repository is `atedgimo/asdlc-sample-calc` (private, created
  with `gh`, `main` = the sample calculator); one clone and one branch `asdlc/<task-id>` per task on the ToolServer PVC
  (`/workspace/tasks/<task-id>`); **only gate-accepted work is pushed** — the Coder's `git_commit` stays local, the
  orchestrator commits and pushes after a passed gate and resets the clone to the last accepted commit after a failed one
  (the rollback requirement above); a **draft PR** is opened automatically on completion; Testing reads `git_diff` /
  `git_log`; credentials = a fine-grained PAT in a Secret mounted into the ToolServer, passed to git per command; push is
  not a HITL point (the commit gate already is). Evaluation items run on fresh clones (`setup` files committed), local-only.
  **Memory**: kagent's `Memory` CRD only offers the Pinecone provider in 0.9.12, so memory is a local `project_memory`
  table written deterministically by the orchestrator (reviewer notes, gate pitfalls, accepted ADR decisions, what landed),
  injected into every prompt as "Project notes", editable on the Agents page, and off for evaluation runs. Not done:
  per-task pods/emptyDir, squash on completion, a Testing clone of its own (it verifies the Coder's clone at the accepted base).

## UI v2 — from a Mockup
After step 8 the user provides a mockup; the board is redesigned against it. The data contract stays (SSE
`snapshot`/`task`/`status` events, `/tasks`, `/features`, decisions, `/cost`, trace links) so the orchestrator is
untouched; the Playwright flows (SSE without reload, approve/changes/reject, reconnect, holding pattern, cost, trace
links) are the acceptance tests for the new layout.

## CI/CD — Two Separate Runner Layers
1. **Eval Gate (regular cloud runner, doesn't need the cluster)**: `langfuse/experiment-action` runs on every PR — checks agent logic (prompts/orchestration code) against a dataset, blocks merge if the score drops below a threshold, comments on the PR with the result
2. **Deploy (self-hosted runner inside the local network)**: after the eval gate is green → build image → push to registry (cloud runner) → `helm upgrade`/`kubectl apply` via a self-hosted runner running inside the VM/local network (required because GitHub cloud runners can't reach the local cluster)
- **Decided and built (step 12, 2026-08-23)**: the eval gate is our own runner (`make eval-run` + `thresholds.yaml` + the
  run-to-run diff), not `langfuse/experiment-action` (the self-hosted Langfuse v4 events-only has no dataset-run API), and it
  runs on the **self-hosted runner inside the VM** because the real agents live there; the cloud runner gets the free layers
  (unit tests ×3, board Playwright, demo eval, chart render, secret guard). The paid PR gate is **switchable** (repository
  variable `ASDLC_EVAL_GATE`, `make eval-gate-on|off`; label `eval:full`; nightly full set; manual dispatch). Images are built
  natively on the runner, tagged by commit sha, imported into k3s and **also pushed to GHCR** (a publication for the cloud
  stage — the VM still uses `imagePullPolicy: Never`). No secrets are stored in GitHub: the gate reads Langfuse/Vertex
  credentials from the cluster at run time. The target repository gets a pytest workflow so the agents' draft PRs show a check.

## Infrastructure: Local First, Cloud Later
- **Development**: k3s inside a local VM (e.g. Multipass, 4 CPU/8GB+), not kind/minikube — k3s gives an experience closer to a real cluster (networking, node-level pressure)
- **Total RAM requirement** (with Langfuse Cloud, not self-hosted): ~16GB comfortable; adding Langfuse self-host dev-mode adds ~4-6GB more
- **GKE budget**: ~800 NIS free credit on the GKE account — save it for the later cloud deployment stage (don't start there), to avoid burning budget on early trial-and-error
- Moving to cloud later: once the system is stable locally, deploy to GKE Autopilot and learn the additional layer (real Ingress, real IAM/ADC, billing)

## Recommended Build Order (each stage stands on its own, working)
1. kagent + `ModelConfig` (Anthropic direct) on an empty local k3s — just confirm a single call works
2. Standalone Coder agent + minimal ToolServer (write_file, run_pytest) — one manual coding task
3. Add Langfuse Cloud tracing around the Coder call
4. Orchestrator as a separate Deployment, talks to Coder via A2A
5. Testing agent + the loop (Coder↔Testing + escalation) — this requires Postgres to persist state (attempt counts, etc.)
6. Add PDM/Architect/Tech Lead — full pipeline, context-passing challenges across 5 agents
7. Live UI (WebSocket/SSE, reads from Postgres/Langfuse) — shows the loop in real time
8. Real HITL — full async approval gate
9. UI v2 from a mockup — redesign the board against a mockup the user provides (see "UI v2 — from a Mockup")
10. Evaluation and dataset — Langfuse datasets + experiments + evaluators (see "Evaluation and Dataset")
11. Git-backed workspace — per-task clones of the user's target repo, accepted work pushed, rollback of rejected attempts, draft PRs, local project memory (see "Git-Backed Workspace") — done
12. CI/CD — eval gate + deploy pipeline as described above (depends on 10 and 11) — done
13. Unifying Helm chart into a single `helm install` — done: `charts/asdlc` renders one whole environment (agents with
    prompts as chart files, ModelConfig, ToolServer + PVC, orchestrator + Postgres, board) per namespace; installed twice
    (staging `asdlc-staging` :31084/:31086 for CI and the eval gate, prod `asdlc` :30084/:30086 for promoted tags);
    kagent + Langfuse stay shared prerequisites, environments separated in Langfuse by the `environment` label
14. Release readiness — delete redundant or unused files; run a security review, a frontend review and an architecture review
    and fix what they find; arrange all documentation (a top-level README that explains the project, its structure, how to
    run it, every component's README consistent); publish as an MIT-licensed project (LICENSE, headers where customary)
15. Coder harness revisited — evaluate **mini-SWE-agent** as the Coder's harness (the brief's BYO option) against the
    current custom read/write/run_pytest loop: same datasets, same gates; keep whichever scores better per cost — **done**:
    a three-arm bake-off (ours · Goose over the same MCP tools · mini-swe-agent bash-only), 3 runs × 8 items each behind
    one env var, no engine branching. Verdict: **keep the current Coder** — perfect scope discipline and reproducibility,
    cheapest and fastest; mini matched its discipline at ~2× the cost and forgot to commit once; Goose was cheapest per
    item but was the only arm to edit a test file, with our own tools. See infra/README.md, step 15.

## Open Questions for Later Discussion
- Evaluation dataset structure: how many "simple" tasks are representative, and what exactly is the golden output for each
- Exact state format between agents (spec/ADR/task schema) that the quality gates enforce
- Whether the ToolServer runs in the same pod as the agent or as a separate service
