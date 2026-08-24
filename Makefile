# =============================================================================
# ASDLC — infrastructure Makefile
#
#   make help          show every target with a one-line description
#   make up            build everything from nothing: VM → k3s+Cilium → kagent → agent → smoke test
#   make down          stop the VM (state kept on disk)
#
# Design rules
#   * Every target is idempotent — safe to re-run.
#   * Long logic lives in infra/scripts/*.sh (each has a header comment);
#     this file only wires targets to scripts and documents them.
#   * Secrets come ONLY from the git-ignored .env (see .env.example).
#   * Works with the stock macOS GNU make 3.81 (no .ONESHELL etc.).
#   * Override any setting on the command line:  make VM_MEM=16G vm-create
# =============================================================================

SHELL        := /bin/bash
.DEFAULT_GOAL := help
SCRIPTS      := infra/scripts

# ---- VM (Multipass) ---------------------------------------------------------
VM_NAME  ?= asdlc
VM_CPUS  ?= 4
VM_MEM   ?= 12G
VM_DISK  ?= 40G
VM_IMAGE ?= 24.04

# ---- Cluster ----------------------------------------------------------------
# K3S_VERSION: empty = latest stable (e.g. v1.33.3+k3s1 to pin)
K3S_VERSION    ?=
CILIUM_VERSION ?= 1.20.1
KUBE_CONTEXT   ?= asdlc

# ---- kagent -----------------------------------------------------------------
# KAGENT_VERSION: chart version (0.9.12 verified 2026-08-22); empty = latest
KAGENT_VERSION ?= 0.9.12
NS             ?= kagent

export VM_NAME VM_CPUS VM_MEM VM_DISK VM_IMAGE
export K3S_VERSION CILIUM_VERSION KUBE_CONTEXT KAGENT_VERSION NS

KUBECTL := kubectl --context $(KUBE_CONTEXT)
HELM    := helm --kube-context $(KUBE_CONTEXT)

##@ Setup

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage: make \033[36m<target>\033[0m   (see README: infra/README.md)\n"} \
	      /^##@/ {printf "\n\033[1m%s\033[0m\n", substr($$0, 5)} \
	      /^[a-zA-Z0-9_-]+:.*?##/ {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo

check-tools: ## Verify host CLIs (multipass kubectl helm jq kagent) and .env keys
	@$(SCRIPTS)/check-tools.sh

##@ VM (Multipass)

vm-create: ## Create the VM if missing, start it if stopped (VM_NAME/VM_CPUS/VM_MEM/VM_DISK/VM_IMAGE)
	@$(SCRIPTS)/vm-create.sh

vm-start: ## Start the VM
	@multipass start $(VM_NAME)

vm-stop: ## Stop the VM — frees host RAM; cluster state persists on disk
	@multipass stop $(VM_NAME)

vm-shell: ## Open a shell inside the VM (kubectl/cilium work there; KUBECONFIG is preset)
	@multipass shell $(VM_NAME)

vm-ip: ## Print the VM IP address
	@multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'

vm-destroy: ## DELETE the VM and its disk (asks for confirmation)
	@read -p "Delete VM '$(VM_NAME)' and ALL its data? [y/N] " a; \
	 if [ "$$a" = "y" ]; then multipass delete $(VM_NAME) && multipass purge && echo "deleted"; else echo "aborted"; fi

##@ Cluster (k3s + Cilium, inside the VM)

k3s-install: ## Install k3s (flannel disabled) + Cilium CNI inside the VM; waits until the node is Ready
	@$(SCRIPTS)/k3s-install.sh

k3s-uninstall: ## Remove k3s + Cilium leftovers (CNI config, BPF maps) from the VM; keeps the VM
	@multipass exec $(VM_NAME) -- sudo /usr/local/bin/k3s-uninstall.sh || true
	@multipass exec $(VM_NAME) -- sudo sh -c 'rm -rf /etc/cni/net.d/*cilium* /var/run/cilium /var/lib/cilium; umount /sys/fs/bpf 2>/dev/null; true'
	@echo "k3s removed. A reboot gives the cleanest slate: multipass restart $(VM_NAME)"

kubeconfig: ## Merge the VM cluster into ~/.kube/config as context KUBE_CONTEXT (backs up first)
	@$(SCRIPTS)/kubeconfig.sh

cluster-status: ## Nodes, kube-system pods and Cilium health
	@$(KUBECTL) get nodes -o wide
	@$(KUBECTL) -n kube-system get pods
	@multipass exec $(VM_NAME) -- cilium status

hubble: ## (Optional) Enable Hubble + UI for eBPF flow visibility; then: multipass exec $(VM_NAME) -- cilium hubble ui
	@multipass exec $(VM_NAME) -- cilium hubble enable --ui
	@multipass exec $(VM_NAME) -- cilium status --wait

##@ kagent

kagent-cli: ## Install the kagent CLI on the host via Homebrew (thin client only)
	@command -v kagent >/dev/null && echo "kagent CLI already installed: $$(command -v kagent)" || brew install kagent

kagent-install: ## Install/upgrade kagent via Helm + create provider Secrets from .env
	@$(SCRIPTS)/kagent-install.sh

kagent-uninstall: ## Uninstall the kagent Helm releases (keeps namespace and Secrets)
	@$(HELM) -n $(NS) uninstall kagent || true
	@$(HELM) -n $(NS) uninstall kagent-crds || true

kagent-status: ## Pods, ModelConfigs and Agents in the kagent namespace
	@$(KUBECTL) -n $(NS) get pods
	@echo; $(KUBECTL) -n $(NS) get modelconfig,agent

dashboard: ## Port-forward the kagent UI to http://localhost:8082 (Ctrl-C to stop) — or use `make ui-url`
	@kagent dashboard

ui-url: ## Print the stable kagent UI address (NodePort 30082 on the VM IP, no port-forward needed)
	@echo "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30082"

##@ Agents

apply: ## Apply the ModelConfig + hello Agent manifests (infra/k8s-manifests/)
	@$(KUBECTL) apply -f infra/k8s-manifests/
	@echo; $(KUBECTL) -n $(NS) get modelconfig,agent

apply-openrouter: ## (Optional) Apply the OpenRouter ModelConfig + agent (needs OPENROUTER_API_KEY in .env)
	@$(KUBECTL) apply -f infra/k8s-manifests/optional/
	@echo; $(KUBECTL) -n $(NS) get modelconfig,agent

smoke-test: ## Invoke the hello agent once — the step-1 exit criterion (AGENT=… PROMPT=… to override)
	@$(SCRIPTS)/smoke-test.sh

##@ Coder (step 2): ToolServer via kmcp + Coder agent

TOOLSERVER_IMAGE ?= asdlc/toolserver:dev
TASK ?= In sample-project, make all tests in tests/test_calc.py pass by editing calc.py only (do not touch the tests). Run the tests after each change. When they pass, commit with a clear message and report what you changed.

kmcp-cli: ## Install the kmcp CLI (kagent's MCP server tooling) into /opt/homebrew/bin if missing
	@command -v kmcp >/dev/null && echo "kmcp already installed: $$(kmcp --version)" || \
	 (curl -fsSL https://raw.githubusercontent.com/kagent-dev/kmcp/refs/heads/main/scripts/get-kmcp.sh | KMCP_INSTALL_DIR=/opt/homebrew/bin bash -s -- --no-sudo)

toolserver-test: ## Run the ToolServer unit tests on the host (uv)
	@cd toolserver && uv run pytest -q

toolserver-build: ## Build the ToolServer image with kmcp (Docker, linux/arm64)
	@kmcp build --project-dir toolserver -t $(TOOLSERVER_IMAGE) --platform linux/arm64

toolserver-load: ## Load the image into the k3s node (docker save → multipass transfer → ctr import)
	@IMAGE=$(TOOLSERVER_IMAGE) $(SCRIPTS)/image-load.sh

toolserver-manifest: ## Regenerate toolserver/k8s/base/mcpserver.yaml with `kmcp deploy --dry-run`
	@kmcp deploy --file toolserver/kmcp.yaml --image $(TOOLSERVER_IMAGE) --namespace $(NS) --transport http \
	   --port 3000 --no-inspector --dry-run -o toolserver/k8s/base/mcpserver.yaml
	@echo "wrote toolserver/k8s/base/mcpserver.yaml (kustomize patch in toolserver/k8s/ adds the workspace volume)"

toolserver-deploy: ## Apply PVC + MCPServer (kustomize) and wait for the pod; show discovered tools
	@$(KUBECTL) apply -k toolserver/k8s
	@$(KUBECTL) -n $(NS) rollout status deploy/toolserver --timeout=180s
	@echo; $(KUBECTL) -n $(NS) get mcpserver,remotemcpserver 2>/dev/null
	@echo; echo "discovered tools:"; $(KUBECTL) -n $(NS) get remotemcpserver toolserver -o jsonpath='{range .status.discoveredTools[*]}{"  - "}{.name}{"\n"}{end}' 2>/dev/null || true

toolserver-redeploy: toolserver-build toolserver-load ## Rebuild, reload and restart the ToolServer
	@$(KUBECTL) -n $(NS) rollout restart deploy/toolserver
	@$(KUBECTL) -n $(NS) rollout status deploy/toolserver --timeout=180s

workspace-reset: ## Re-seed /workspace/sample-project (fresh git repo, 2 failing tests)
	@$(KUBECTL) -n $(NS) exec deploy/toolserver -- python src/seed.py --force

workspace-shell: ## Shell inside the ToolServer pod (workspace at /workspace)
	@$(KUBECTL) -n $(NS) exec -it deploy/toolserver -- bash

workspace-pytest: ## Run pytest on /workspace/sample-project inside the ToolServer pod
	@$(KUBECTL) -n $(NS) exec deploy/toolserver -- sh -c 'cd /workspace/sample-project && PYTHONPATH=. python -m pytest -q -p no:cacheprovider && git log --oneline | head -5'

coder-apply: ## (step 13: agents live in charts/asdlc) Re-render prod — edit charts/asdlc/files/agents/coder.md, then this
	@echo "agents moved into charts/asdlc (step 13) — deploying prod"; $(MAKE) asdlc-deploy ENV=prod

coder-task: ## Give the Coder one task (TASK="..." to override) — the step-2 exit criterion
	@AGENT=coder INVOKE_TIMEOUT=5m PROMPT="$(TASK)" $(SCRIPTS)/smoke-test.sh

coder-up: kmcp-cli toolserver-test toolserver-build toolserver-load toolserver-deploy workspace-reset coder-apply coder-task ## Everything for step 2, in order

##@ Langfuse (step 3): self-hosted tracing on the same k3s

LF_NS ?= langfuse

langfuse-install: ## cert-manager + clickhouse-operator + Secret + Langfuse chart 2.0.0 (dev mode); bounded waits
	@$(SCRIPTS)/langfuse-install.sh

langfuse-status: ## Pods, PVCs and ClickHouse CRs in the langfuse namespace + node usage
	@$(KUBECTL) -n $(LF_NS) get pods
	@echo; $(KUBECTL) -n $(LF_NS) get pvc
	@echo; $(KUBECTL) -n $(LF_NS) get clickhouseclusters,keeperclusters 2>/dev/null || true
	@echo; $(KUBECTL) top nodes 2>/dev/null || true

langfuse-url: ## Print the Langfuse UI address (NodePort 30300) and the login user
	@echo "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30300   (user: $$(grep '^LANGFUSE_INIT_USER_EMAIL=' .env | cut -d= -f2), password in .env)"

langfuse-uninstall: ## Remove the Langfuse release + its PVCs (keeps cert-manager and the operator; asks first)
	@read -p "Uninstall Langfuse and DELETE its data (PVCs) in namespace $(LF_NS)? [y/N] " a; \
	 if [ "$$a" = "y" ]; then $(HELM) -n $(LF_NS) uninstall langfuse || true; $(KUBECTL) -n $(LF_NS) delete pvc --all; $(KUBECTL) -n $(LF_NS) delete secret langfuse; echo "removed"; else echo "aborted"; fi

langfuse-models: ## Register model prices in Langfuse (gemini-2.5-flash/-lite, 3.6-flash, 3.5-flash-lite) so traces show cost
	@$(SCRIPTS)/langfuse-models.sh

langfuse-otel: ## Wire the Coder pod's OpenTelemetry export into Langfuse (Secret + agent restart)
	@$(SCRIPTS)/langfuse-otel-secret.sh
	@$(MAKE) coder-apply
	@$(KUBECTL) -n $(NS) rollout restart deploy/coder >/dev/null && $(KUBECTL) -n $(NS) rollout status deploy/coder --timeout=180s

trace-test: ## Run one Coder task through experiments/trace_coder.py (@observe) and print the Langfuse trace URL
	@cd experiments && uv run python trace_coder.py

langfuse-up: langfuse-install langfuse-models langfuse-otel trace-test ## Everything for step 3, in order

##@ Orchestrator (step 4): deterministic service driving agents over A2A

ORCH_IMAGE ?= asdlc/orchestrator:dev
ORCH_NS    ?= asdlc
GOAL ?= make all tests in tests/test_calc.py pass by editing calc.py only (do not touch the tests). Run the tests after each change. When they pass, commit with a clear message and report what you changed.

orch-test: ## Run the orchestrator's offline tests (FakeA2A on a real fixture; no cluster needed)
	@cd orchestrator && uv run pytest -q

orch-build: ## Build the orchestrator image (hand-written Dockerfile, linux/arm64)
	@docker build --platform linux/arm64 -t $(ORCH_IMAGE) orchestrator

orch-load: ## Load the orchestrator image into the k3s node
	@IMAGE=$(ORCH_IMAGE) $(SCRIPTS)/image-load.sh

orch-lint: ## helm lint + offline render of orchestrator/chart (no cluster changes)
	@helm lint orchestrator/chart
	@$(HELM) template orchestrator orchestrator/chart -n $(ORCH_NS) >/dev/null && echo "chart renders"

orch-template: ## Render the orchestrator chart to stdout (what `orch-deploy` would apply)
	@$(HELM) template orchestrator orchestrator/chart -n $(ORCH_NS)

orch-deps: ## Fetch the chart's subcharts (postgres) into orchestrator/chart/charts (helm dependency update)
	@$(HELM) dependency update orchestrator/chart >/dev/null && ls orchestrator/chart/charts

orch-deploy: orch-deps ## Secrets (langfuse-keys, orchestrator-postgres) + helm upgrade --install orchestrator/chart (--wait ≤5 min) + /healthz
	@$(SCRIPTS)/langfuse-keys-secret.sh
	@$(SCRIPTS)/orch-db-secret.sh
	@$(HELM) upgrade --install orchestrator orchestrator/chart -n $(ORCH_NS) --create-namespace \
	   --set image.repository=$(word 1,$(subst :, ,$(ORCH_IMAGE))) --set image.tag=$(word 2,$(subst :, ,$(ORCH_IMAGE))) \
	   --wait --timeout 5m
	@echo; curl -s -m 10 "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084/healthz"; echo

orch-uninstall: ## helm uninstall the orchestrator (the state PVC is kept: helm.sh/resource-policy keep)
	@$(HELM) -n $(ORCH_NS) uninstall orchestrator

orch-ui: ## Print the built-in UI address (NodePort 30084)
	@echo "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084/   (API docs: /docs)"

orch-redeploy: orch-build orch-load ## Rebuild, reload and restart the orchestrator
	@$(KUBECTL) -n $(ORCH_NS) rollout restart deploy/orchestrator
	@$(KUBECTL) -n $(ORCH_NS) rollout status deploy/orchestrator --timeout=180s

orch-status: ## Pods, PVC and Services of the orchestrator
	@$(KUBECTL) -n $(ORCH_NS) get pods,pvc,svc

orch-logs: ## Last 50 log lines of the orchestrator
	@$(KUBECTL) -n $(ORCH_NS) logs deploy/orchestrator --tail=50

orch-url: ## Print the orchestrator API address (NodePort 30084)
	@echo "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084"

orch-task: ## Submit one task to the orchestrator and follow the loop (GOAL="..." PROJECT=… AGENT=… MAX_LOOPS=…)
	@GOAL="$(GOAL)" PROJECT="$(PROJECT)" AGENT="$(AGENT)" MAX_LOOPS="$(MAX_LOOPS)" $(SCRIPTS)/orch-task.sh

orch-test-db: ## Postgres repository tests against a throwaway postgres:18 container on the Mac (bounded)
	@$(SCRIPTS)/orch-test-db.sh

orch-db-shell: ## psql into the orchestrator's Postgres (pod orchestrator-postgres-0)
	@$(KUBECTL) -n $(ORCH_NS) exec -it orchestrator-postgres-0 -- sh -c 'psql -U "$$USERDB_USER" -d "$$POSTGRES_DB"'

testing-apply: ## (step 13: agents live in charts/asdlc) Re-render prod — edit charts/asdlc/files/agents/testing.md, then this
	@echo "agents moved into charts/asdlc (step 13) — deploying prod"; $(MAKE) asdlc-deploy ENV=prod

loop-demo: ## Escalation demo: an impossible goal with MAX_LOOPS=1 → the task ends `escalated` with feedback
	@GOAL="Make every test in tests/ pass WITHOUT creating, editing or deleting any file (you are not allowed to call write_file). Run the tests and report." MAX_LOOPS=1 $(SCRIPTS)/orch-task.sh || true

orch-up: orch-test orch-lint orch-build orch-load testing-apply orch-deploy workspace-reset orch-task ## Everything for steps 4–5, in order

##@ Feature pipeline (step 6): PDM → Architect → Tech Lead → Coder ↔ Testing, with human approvals

vertex-setup: ## Gemini on Vertex AI in a dedicated GCP project (prints each gcloud change; runs them only with CONFIRM=yes)
	@$(SCRIPTS)/vertex-setup.sh

vertex-secret: ## Secret kagent-google-creds + ModelConfig gemini-vertex (rendered from .env)
	@$(SCRIPTS)/vertex-secret.sh

vertex-probe: ## Point `hello` at gemini-vertex and run PROBE_N (5) smoke tests; list Vertex quotas
	@$(SCRIPTS)/vertex-probe.sh

agents-apply: ## (step 13) hello from infra/k8s-manifests; the five pipeline agents render from charts/asdlc per environment
	@$(KUBECTL) apply -f infra/k8s-manifests/agent-hello.yaml
	@$(KUBECTL) -n $(NS) wait --for=condition=Ready agent/hello --timeout=180s
	@echo "the pipeline agents live in charts/asdlc — make asdlc-deploy ENV=staging|prod applies them"

feature: ## Submit a feature request file (FILE=requests/<name>.md; AUTO=1 skips approvals) and follow it to its first stop
	@FILE="$(FILE)" AUTO="$(AUTO)" MAX_LOOPS="$(MAX_LOOPS)" $(SCRIPTS)/orch-feature.sh

pending: ## List tasks waiting for a human decision
	@curl -s -m 10 "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084/tasks?state=awaiting_approval" | jq -r '.[] | "\(.id)  \(.pending.step) (attempt #\(.pending.attempt_n))  \(.spec.goal)"'

approve: ## Approve the pending step of task ID=… and follow to the next stop
	@ID="$(ID)" DECISION=approve COMMENT="$(COMMENT)" $(SCRIPTS)/orch-decide.sh

changes: ## Send the pending step of task ID=… back with COMMENT='…' (the step re-runs with your feedback)
	@ID="$(ID)" DECISION=changes COMMENT="$(COMMENT)" $(SCRIPTS)/orch-decide.sh

retry: ## Resume an escalated task ID=… (optional COMMENT='…' as feedback)
	@ID="$(ID)" DECISION=retry COMMENT="$(COMMENT)" $(SCRIPTS)/orch-decide.sh

cancel: ## Cancel task ID=…
	@ID="$(ID)" DECISION=cancel COMMENT="$(COMMENT)" $(SCRIPTS)/orch-decide.sh

feature-demo: ## The step-6 walkthrough: submit requests/add-power-and-sqrt.md and stop at the first approval
	@$(MAKE) feature FILE=requests/add-power-and-sqrt.md

##@ Data UI (step 5): one browser over every datastore

dbgate-deploy: ## DbGate (3× Postgres, Valkey, ClickHouse pre-configured from the existing Secrets) → http://<vm-ip>:30085
	@$(SCRIPTS)/dbgate-secret.sh
	@$(KUBECTL) apply -f infra/dbgate/dbgate.yaml
	@$(KUBECTL) -n $(ORCH_NS) rollout status deploy/dbgate --timeout=240s
	@$(MAKE) dbgate-url

dbgate-url: ## Print the DbGate address
	@echo "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30085"

dbgate-logs: ## Last 40 log lines of DbGate
	@$(KUBECTL) -n $(ORCH_NS) logs deploy/dbgate --tail=40

# ---- Live UI (step 7) -------------------------------------------------------
UI_IMAGE ?= asdlc/ui:dev
UI_NS    ?= $(ORCH_NS)

##@ Live UI (step 7): the strip board — SSE live updates, HITL rail, cost ticker, trace links

board-install: ## npm ci in ui/ and fetch Playwright's Chromium (first time only)
	@cd ui && npm ci --no-audit --no-fund && npx playwright install chromium

board-demo: ## Deterministic demo backend on :8080 (real engine, canned agents; DEMO_DELAY=s per tool call) — pair with `make board-dev`
	@cd orchestrator && DEMO_DELAY=$${DEMO_DELAY:-1} DEMO_TESTING_FAIL_FIRST=$${DEMO_TESTING_FAIL_FIRST:-1} uv run python -m asdlc_orchestrator.demo

board-dev: ## Vite dev server on http://127.0.0.1:5173, /api → the demo backend (:8080) unless API_TARGET=http://host:port
	@cd ui && API_TARGET=$${API_TARGET:-http://127.0.0.1:8080} npm run dev

board-dev-cluster: ## Vite dev server with /api → the cluster's orchestrator (NodePort 30084)
	@cd ui && API_TARGET=http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084 npm run dev

board-typecheck: ## tsc -b over ui/
	@cd ui && npm run typecheck

board-e2e: ## Playwright (headless Chromium) against the demo backend: SSE no-reload updates, approve/changes/reject, reconnect, holding pattern, cost, trace links
	@cd ui && npx playwright test

board-smoke: ## Live smoke on the deployed board: file requests/add-power-and-sqrt.md, watch PDM status lines, approve the spec, check trace link + cost (≈ $0.02)
	@cd ui && BOARD_URL=http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30086 npx playwright test -c playwright.live.config.ts

board-build: ## Build the UI image (node build → nginx serving dist + proxying /api), linux/arm64
	@docker build --platform linux/arm64 -t $(UI_IMAGE) ui

board-load: ## Load the UI image into the k3s node
	@IMAGE=$(UI_IMAGE) $(SCRIPTS)/image-load.sh

board-lint: ## helm template ui/chart
	@$(HELM) template asdlc-ui ui/chart -n $(UI_NS) >/dev/null && echo "chart renders"

board-deploy: ## helm upgrade --install asdlc-ui ui/chart (Deployment + NodePort 30086, --wait ≤3 min) and print the address
	@$(HELM) upgrade --install asdlc-ui ui/chart -n $(UI_NS) --create-namespace \
	   --set image.repository=$(word 1,$(subst :, ,$(UI_IMAGE))) --set image.tag=$(word 2,$(subst :, ,$(UI_IMAGE))) \
	   --wait --timeout 3m
	@$(MAKE) board-url

board-redeploy: board-build board-load ## Rebuild + reload the image and restart the UI pod
	@$(KUBECTL) -n $(UI_NS) rollout restart deploy/asdlc-ui
	@$(KUBECTL) -n $(UI_NS) rollout status deploy/asdlc-ui --timeout=120s

board-url: ## Print the strip board address (NodePort 30086)
	@echo "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30086"

board-logs: ## Last 40 log lines of the UI pod (nginx)
	@$(KUBECTL) -n $(UI_NS) logs deploy/asdlc-ui --tail=40

board-uninstall: ## Remove the UI release
	@$(HELM) -n $(UI_NS) uninstall asdlc-ui

board-up: board-install board-typecheck board-e2e board-build board-load board-deploy ## Everything for step 7, in order

##@ HITL (step 8): tool-approval gates (kagent requireApproval) cascading to the board

hitl-apply: ## (step 13) requireApproval lives in charts/asdlc/values.yaml (agents.coder.requireApproval) — re-render prod
	@echo "agents moved into charts/asdlc (step 13) — deploying prod"; $(MAKE) asdlc-deploy ENV=prod

hitl-smoke: ## Live: a code task pauses before git_commit → (RESTART=1: restart the orchestrator while paused) → approve from the API → commit lands → Testing → done (≈ $0.01)
	@RESTART="$(RESTART)" DECISION="$${DECISION:-approve}" COMMENT="$(COMMENT)" $(SCRIPTS)/hitl-smoke.sh

##@ Evaluation (step 10): datasets in the repo + Langfuse, the orchestrator as the harness, code + judge evaluators

eval-install: ## uv sync the experiments project (langfuse, pyyaml, google-genai, the orchestrator as an editable dependency)
	@cd experiments && uv sync

eval-datasets: ## Push experiments/datasets/*.yaml into Langfuse datasets asdlc/<family> (create-or-update by item id)
	@cd experiments && set -a && . ../.env && set +a && LANGFUSE_BASE_URL="$${LANGFUSE_BASE_URL:-http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30300}" uv run python -m eval.datasets_sync

eval-run: ## Run FAMILY=all|pdm|architect|techlead|coder|testing|e2e through the cluster (RUN=<name>, LIMIT=<n>, TAG=regression, JUDGE=vertex|fake|none, CONCURRENCY=<n>, RETRIES=<n> re-runs items whose outcome was unexpected); report in experiments/runs/
	@cd experiments && set -a && { [ -f ../.env ] && . ../.env || true; } && set +a && \
	   ORCH_URL="$${ORCH_URL:-http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084}" \
	   LANGFUSE_BASE_URL="$${LANGFUSE_BASE_URL:-http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30300}" \
	   KUBE_CONTEXT=$(KUBE_CONTEXT) NS=$(NS) PYTHONUNBUFFERED=1 \
	   uv run python -m eval.run --target cluster --family "$${FAMILY:-all}" $${RUN:+--run "$$RUN"} $${LIMIT:+--limit "$$LIMIT"} $${TAG:+--tag "$$TAG"} $${JUDGE:+--judge "$$JUDGE"} $${CONCURRENCY:+--concurrency "$$CONCURRENCY"} $${RETRIES:+--retry-failed "$$RETRIES"}

eval-demo: ## The whole harness for free: demo backend + every family + the fake judge → experiments/runs/<run>.json
	@FAMILY="$(FAMILY)" LIMIT="$(LIMIT)" RUN="$(RUN)" $(SCRIPTS)/eval-demo.sh

eval-report: ## Print the report of RUN=<name> (default: the latest), re-checked against the current thresholds; exit 1 below them
	@cd experiments && uv run python -m eval.report $(RUN)

eval-test: ## Unit tests of the harness (evaluators, datasets, report) + the runner on the in-process demo backend
	@cd experiments && uv run pytest -q

eval-up: eval-install eval-test eval-demo ## Everything free for step 10, in order (the paid runs are `make eval-run`)

##@ Git-backed workspace (step 11): the agents' own target repo, per-task clones, rollback of rejected attempts, draft PRs, project memory

TARGET_REPO ?= atedgimo/asdlc-sample-calc
export TARGET_REPO

repo-create: ## Create the private target repository TARGET_REPO on GitHub (gh) and push the sample calculator as main — outward action: needs CONFIRM=yes
	@CONFIRM="$(CONFIRM)" $(SCRIPTS)/repo-create.sh

repo-secret: ## Secret kagent/asdlc-target-repo (token + repo) from .env GITHUB_TARGET_TOKEN / TARGET_REPO, then restart the ToolServer so it mounts it
	@$(SCRIPTS)/repo-secret.sh
	@$(KUBECTL) -n $(NS) rollout restart deploy/toolserver >/dev/null
	@$(KUBECTL) -n $(NS) rollout status deploy/toolserver --timeout=180s

workspace-health: ## Can the ToolServer reach the target repository with its token? (orchestrator GET /workspace → ToolServer /workspace/health)
	@curl -s -m 40 "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084/workspace" | jq .

workspace-clones: ## List the per-task clones on the PVC (/workspace/tasks/<task-id>) with their branch and last commit
	@$(KUBECTL) -n $(NS) exec deploy/toolserver -- sh -c 'for d in /workspace/tasks/*/; do [ -d "$$d/.git" ] || continue; printf "%-44s %s\n" "$$d" "$$(git -C "$$d" log --oneline -1 2>/dev/null)"; done; [ -d /workspace/tasks ] || echo "no clones yet"'

workspace-gc: ## Remove the clones of finished tasks (completed / failed / cancelled) untouched for HOURS (default 24); the remote branches stay
	@curl -s -m 120 -X POST "http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084/workspace/gc?hours=$${HOURS:-24}" | jq .

memory: ## Print the project notes the prompts carry (PROJECT=sample-project); add one with NOTE='…', retire one with FORGET=<id>
	@base="http://$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'):30084"; \
	 if [ -n "$(NOTE)" ]; then curl -s -m 10 -X POST "$$base/memory" -H 'Content-Type: application/json' -d "$$(jq -nc --arg p "$${PROJECT:-sample-project}" --arg n "$(NOTE)" '{project: $$p, note: $$n}')" | jq -c .; fi; \
	 if [ -n "$(FORGET)" ]; then curl -s -m 10 -X DELETE "$$base/memory/$(FORGET)" | jq -c .; fi; \
	 curl -s -m 10 "$$base/memory?project=$${PROJECT:-sample-project}" | jq -r '.notes[] | "\(.id)\t[\(.kind)]\t\(.note)\t(\(.source_task // "you"))"'

git-smoke: ## Live: a code task on its own clone → accepted work pushed to asdlc/<id> → draft PR (REJECT=1: the first attempt is rejected and rolled back first; SMOKE_GOAL='…') ≈ $0.02
	@REJECT="$(REJECT)" GOAL="$(SMOKE_GOAL)" $(SCRIPTS)/git-smoke.sh

git-up: toolserver-test toolserver-redeploy toolserver-deploy repo-secret orch-test orch-redeploy orch-deploy testing-apply hitl-apply board-redeploy git-smoke ## Everything for step 11 after `make repo-create CONFIRM=yes` and the PAT in .env

##@ CI/CD (step 12): cloud CI for the free layers, a self-hosted runner in the VM for the eval gate and the deploys

IMAGE_TAG ?= sha-$(shell git rev-parse --short=7 HEAD)
GHCR      ?= ghcr.io/atedgimo

guard: ## Secret-pattern scan over every tracked file (the CI `guard` job); `infra/scripts/secret-guard.sh --staged` = a pre-commit hook
	@$(SCRIPTS)/secret-guard.sh

eval-diff: ## Compare two evaluation runs item by item: make eval-diff B=<run> [A=<run>] (A defaults to thresholds.yaml's baseline); exit 1 on regressions
	@cd experiments && uv run python -m eval.diff $(A) $(B)

eval-baseline: ## Point thresholds.yaml's baseline at RUN=<run> — an explicit, reviewed commit (docs/evaluation-strategy.md)
	@test -f experiments/runs/$(RUN).json || { echo "no experiments/runs/$(RUN).json"; exit 1; }
	@sed -i '' 's/^baseline: .*/baseline: $(RUN)/' experiments/thresholds.yaml && grep -n '^baseline:' experiments/thresholds.yaml

eval-gate-on: ## Enable the paid PR eval gate (repository variable ASDLC_EVAL_GATE=on → .github/workflows/eval-gate.yml runs on every PR, ≈ $0.05)
	@$(SCRIPTS)/eval-gate.sh on

eval-gate-off: ## Disable the PR eval gate (the cloud CI, manual runs and the nightly are unaffected)
	@$(SCRIPTS)/eval-gate.sh off

eval-gate-status: ## Print the gate variable
	@$(SCRIPTS)/eval-gate.sh status

runner-install: ## Install the GitHub Actions runner (+ docker, helm, uv, gh) as a systemd service INSIDE the VM, label asdlc-vm — CONFIRM=yes
	@CONFIRM="$(CONFIRM)" $(SCRIPTS)/runner-install.sh

runner-status: ## The runner: GitHub's view (online/offline/busy), the service in the VM, the gate variable
	@$(SCRIPTS)/runner-status.sh

runner-remove: ## Stop, unregister and delete the runner from the VM and GitHub — CONFIRM=yes
	@REMOVE=yes CONFIRM="$(CONFIRM)" $(SCRIPTS)/runner-status.sh

ci-build: ## Build the three images natively, tagged IMAGE_TAG (sha-<7>): asdlc/toolserver, asdlc/orchestrator, asdlc/ui
	@docker build --platform linux/arm64 -t asdlc/toolserver:$(IMAGE_TAG) toolserver
	@docker build --platform linux/arm64 -t asdlc/orchestrator:$(IMAGE_TAG) orchestrator
	@docker build --platform linux/arm64 -t asdlc/ui:$(IMAGE_TAG) ui

ci-import: ## Put the three IMAGE_TAG images into k3s containerd (inside the VM: docker save | k3s ctr import; from the Mac: image-load.sh)
	@for n in toolserver orchestrator ui; do IMAGE=asdlc/$$n:$(IMAGE_TAG) $(SCRIPTS)/ci-import.sh; done

ci-push: ## Push the three images to GHCR as $(GHCR)/asdlc-<name>:$(IMAGE_TAG) and :main (docker login ghcr.io first; CI uses GITHUB_TOKEN)
	@for n in toolserver orchestrator ui; do docker tag asdlc/$$n:$(IMAGE_TAG) $(GHCR)/asdlc-$$n:$(IMAGE_TAG) && docker push -q $(GHCR)/asdlc-$$n:$(IMAGE_TAG) \
	   && docker tag asdlc/$$n:$(IMAGE_TAG) $(GHCR)/asdlc-$$n:main && docker push -q $(GHCR)/asdlc-$$n:main && echo "pushed $(GHCR)/asdlc-$$n:$(IMAGE_TAG) (+ :main)"; done

ci-deploy: ## Roll the cluster to IMAGE_TAG: helm upgrade orchestrator + ui, ToolServer via kustomize, agents applied, rollouts awaited
	@IMAGE_TAG=$(IMAGE_TAG) $(SCRIPTS)/ci-deploy.sh

ci-smoke: ## Unpaid post-deploy checks: /healthz, /workspace reachable, every agent Ready, the board answers
	@$(SCRIPTS)/ci-smoke.sh

sample-repo-ci: ## Commit .github/workflows/tests.yml (pytest on push/PR) to TARGET_REPO so the agents' draft PRs get a check — CONFIRM=yes
	@CONFIRM="$(CONFIRM)" $(SCRIPTS)/sample-repo-ci.sh

ci-up: guard runner-install eval-gate-on ## Everything for step 12 on the host side (CONFIRM=yes for the runner); the workflows do the rest

##@ Umbrella (step 13): one helm install per environment — staging (CI's) and prod (promoted tags)

ASDLC_ENV_CASE = case "$(ENV)" in prod) rel=asdlc; ns=asdlc; oport=30084; bport=30086;; staging|"") rel=asdlc-staging; ns=asdlc-staging; oport=31084; bport=31086;; *) echo "ENV must be staging or prod"; exit 2;; esac

asdlc-lint: ## helm dependency update + lint + render charts/asdlc with both env files
	@helm dependency update charts/asdlc >/dev/null
	@helm lint charts/asdlc
	@for e in staging prod; do helm template asdlc-$$e charts/asdlc -n asdlc-$$e -f envs/$$e.yaml >/dev/null && echo "envs/$$e.yaml renders"; done

asdlc-secrets: ## Create ENV=staging|prod's namespace Secrets from .env (kagent-google-creds, langfuse-otel, asdlc-target-repo, langfuse-keys, orchestrator-postgres)
	@$(ASDLC_ENV_CASE); \
	 SECRET_ONLY=1 NS=$$ns $(SCRIPTS)/vertex-secret.sh && NS=$$ns $(SCRIPTS)/langfuse-otel-secret.sh && NS=$$ns $(SCRIPTS)/repo-secret.sh \
	 && ORCH_NS=$$ns $(SCRIPTS)/langfuse-keys-secret.sh && ORCH_NS=$$ns $(SCRIPTS)/orch-db-secret.sh

asdlc-deploy: ## Deploy ENV=staging|prod at TAG=sha-<7> (default: the current commit; images must be in the node — ci-build + ci-import)
	@$(ASDLC_ENV_CASE); DEPLOY_ENV=$${ENV:-staging} IMAGE_TAG="$${TAG:-$(IMAGE_TAG)}" $(SCRIPTS)/ci-deploy.sh

asdlc-status: ## The ENV=staging|prod environment: release, pods, images, endpoints
	@$(ASDLC_ENV_CASE); \
	 $(HELM) -n $$ns list; echo; $(KUBECTL) -n $$ns get pods,agents,mcpserver 2>/dev/null; echo; \
	 ip=$$(multipass info $(VM_NAME) --format json | jq -r '.info["$(VM_NAME)"].ipv4[0]'); \
	 echo "orchestrator http://$$ip:$$oport   board http://$$ip:$$bport"

asdlc-uninstall: ## Remove the ENV=staging|prod release (PVCs with keep policy survive) — CONFIRM=yes
	@test "$(CONFIRM)" = yes || { echo "re-run with CONFIRM=yes"; exit 1; }
	@$(ASDLC_ENV_CASE); $(HELM) -n $$ns uninstall $$rel

asdlc-migrate: ## One-time: move PROD onto the umbrella (keeps the task history) — TAG=sha-<7> CONFIRM=yes
	@TAG="$(TAG)" CONFIRM="$(CONFIRM)" $(SCRIPTS)/asdlc-migrate.sh

promote: ## Roll PROD to TAG=sha-<7> (a tag staging already runs) and smoke it — CONFIRM=yes
	@test "$(CONFIRM)" = yes || { echo "promoting to prod — re-run with CONFIRM=yes"; exit 1; }
	@test -n "$(TAG)" || { echo "TAG=sha-<7> is required (see the staging deploy summary)"; exit 1; }
	@$(MAKE) asdlc-deploy ENV=prod TAG=$(TAG)
	@ORCH_NS=asdlc AGENTS_NS=asdlc $(SCRIPTS)/ci-smoke.sh

##@ Lifecycle

up: check-tools vm-create k3s-install kubeconfig kagent-cli kagent-install apply smoke-test ## Everything: VM → k3s+Cilium → kubeconfig → kagent → agent → smoke test

down: vm-stop ## Stop the VM (all state kept; `make vm-create` resumes)

nuke: vm-destroy ## Destroy the VM and remove its kube context/cluster/user from ~/.kube/config
	@kubectl config delete-context $(KUBE_CONTEXT) 2>/dev/null || true
	@kubectl config delete-cluster $(KUBE_CONTEXT) 2>/dev/null || true
	@kubectl config delete-user    $(KUBE_CONTEXT) 2>/dev/null || true

.PHONY: help check-tools vm-create vm-start vm-stop vm-shell vm-ip vm-destroy \
        k3s-install k3s-uninstall kubeconfig cluster-status hubble \
        kagent-cli kagent-install kagent-uninstall kagent-status dashboard ui-url \
        apply apply-openrouter smoke-test up down nuke \
        kmcp-cli toolserver-test toolserver-build toolserver-load toolserver-manifest toolserver-deploy \
        toolserver-redeploy workspace-reset workspace-shell workspace-pytest coder-apply coder-task coder-up \
        langfuse-install langfuse-models langfuse-status langfuse-url langfuse-uninstall langfuse-otel trace-test langfuse-up \
        orch-test orch-lint orch-template orch-build orch-load orch-deps orch-deploy orch-uninstall orch-ui orch-redeploy orch-status orch-logs orch-url orch-task \
        orch-test-db orch-db-shell testing-apply loop-demo orch-up dbgate-deploy dbgate-url dbgate-logs \
        vertex-setup vertex-secret vertex-probe agents-apply feature pending approve changes retry cancel feature-demo \
        board-install board-demo board-dev board-dev-cluster board-typecheck board-e2e board-build board-load board-lint board-deploy board-redeploy board-url board-logs board-uninstall board-smoke board-up \
        hitl-apply hitl-smoke eval-install eval-datasets eval-run eval-demo eval-report eval-test eval-up
