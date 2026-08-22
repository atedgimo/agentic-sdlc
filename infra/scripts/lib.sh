#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# lib.sh — shared helpers for infra/scripts/*.sh
#
# Source it at the top of every script:
#     . "$(dirname "$0")/lib.sh"
#
# What it does:
#   * strict mode (set -euo pipefail)
#   * loads secrets from <repo>/.env (git-ignored) into the environment
#   * applies default values for every setting the Makefile can override
#   * provides log/ok/warn/die and small Multipass helpers
# -----------------------------------------------------------------------------
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export REPO_ROOT

# Secrets: KEY=value lines, never committed.
if [ -f "$REPO_ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$REPO_ROOT/.env"
  set +a
fi

# Defaults (the Makefile exports the same names; env wins).
: "${VM_NAME:=asdlc}"
: "${VM_CPUS:=4}"
: "${VM_MEM:=12G}"
: "${VM_DISK:=40G}"
: "${VM_IMAGE:=24.04}"
: "${K3S_VERSION:=}"
: "${CILIUM_VERSION:=1.20.1}"
: "${KAGENT_VERSION:=}"
: "${KUBE_CONTEXT:=asdlc}"
: "${NS:=kagent}"

log()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m  ✔\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m  !\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m  ✘\033[0m %s\n' "$*" >&2; exit 1; }

need() { command -v "$1" >/dev/null 2>&1 || die "'$1' is required but not installed"; }

# ---- Multipass helpers -------------------------------------------------------
vm_exists() { multipass info "$VM_NAME" >/dev/null 2>&1; }
vm_state()  { multipass info "$VM_NAME" --format json | jq -r ".info[\"$VM_NAME\"].state"; }
vm_ip()     { multipass info "$VM_NAME" --format json | jq -r ".info[\"$VM_NAME\"].ipv4[0]"; }

# ---- Multipass exec wrappers ----------------------------------------------------
# Two hard-won rules (both cause `multipass exec` to hang forever otherwise):
#   1. Never redirect the HOST side of `multipass exec` to /dev/null. If you need a quiet
#      probe, silence it INSIDE the guest (see vm_quiet).
#   2. Every call gets a hard cap (VM_EXEC_TIMEOUT, default 600 s) via perl's alarm —
#      macOS has no `timeout` — so a hung session fails loudly instead of blocking forever.
: "${VM_EXEC_TIMEOUT:=600}"
_mp_exec() { perl -e 'alarm shift; exec @ARGV' "$VM_EXEC_TIMEOUT" multipass exec "$VM_NAME" -- "$@"; }

# Run a single command inside the VM (output visible):   vm_exec kubectl get nodes
vm_exec()   { _mp_exec "$@"; }

# Quiet probe — exit code only, output discarded in the guest:   vm_quiet test -x /usr/local/bin/k3s
vm_quiet()  { _mp_exec bash -c 'exec "$@" >/dev/null 2>&1' _ "$@"; }

# Run a multi-line bash script inside the VM, with KUBECONFIG preset. The script is read
# from stdin (heredoc) and handed over as an argument — not streamed — e.g.
#     vm_script <<'EOF'
#     kubectl get nodes
#     EOF
# Extra env for the guest can be passed as arguments:  vm_script FOO=bar <<'EOF' ... EOF
vm_script() {
  local script
  script="$(cat)"
  _mp_exec env KUBECONFIG=/etc/rancher/k3s/k3s.yaml "$@" bash -c "$script"
}

# Fail if the VM is missing or stopped; if it is booting ("Starting"/"Restarting"),
# wait up to 2 minutes for it to be Running *and* reachable over SSH.
require_vm() {
  vm_exists || die "VM '$VM_NAME' not found — run 'make vm-create' first"
  local state i
  for i in $(seq 1 24); do
    state="$(vm_state)"
    case "$state" in
      Running)  vm_quiet true && return 0 ;;
      Starting|Restarting|Unknown) ;;
      *) die "VM '$VM_NAME' is $state — run 'make vm-start'" ;;
    esac
    [ "$i" -eq 1 ] && log "Waiting for VM '$VM_NAME' ($state) to become reachable"
    sleep 5
  done
  die "VM '$VM_NAME' did not become reachable in time (state: $(vm_state))"
}
