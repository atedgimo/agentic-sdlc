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
        apply apply-openrouter smoke-test up down nuke
