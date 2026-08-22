#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# kubeconfig.sh — make the VM cluster reachable from the host's kubectl/helm.
#
#   1. copy /etc/rancher/k3s/k3s.yaml out of the VM
#   2. point it at the VM IP and rename cluster/context/user "default" → KUBE_CONTEXT
#   3. back up ~/.kube/config, drop any stale KUBE_CONTEXT entries, merge, chmod 600
#   4. switch to the context and run `kubectl get nodes`
#
# Re-run this whenever the VM IP changes (see infra/README.md → Troubleshooting).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need multipass; need jq; need kubectl
require_vm

VM_IP="$(vm_ip)"
KUBE_DIR="$HOME/.kube"
MAIN="$KUBE_DIR/config"
PART="$KUBE_DIR/$KUBE_CONTEXT.yaml"
mkdir -p "$KUBE_DIR"

log "Fetching kubeconfig from '$VM_NAME' ($VM_IP)"
vm_exec cat /etc/rancher/k3s/k3s.yaml \
  | sed -e "s#https://127.0.0.1:6443#https://${VM_IP}:6443#" \
        -e "s/: default\$/: ${KUBE_CONTEXT}/" \
  > "$PART"
chmod 600 "$PART"
ok "wrote $PART"

if [ -f "$MAIN" ]; then
  bak="$MAIN.bak-$(date +%Y%m%d-%H%M%S)"
  cp "$MAIN" "$bak"
  ok "backed up $MAIN → $bak"
  # remove stale entries so the merge picks up the new server/certs
  kubectl config delete-context "$KUBE_CONTEXT" >/dev/null 2>&1 || true
  kubectl config delete-cluster "$KUBE_CONTEXT" >/dev/null 2>&1 || true
  kubectl config delete-user    "$KUBE_CONTEXT" >/dev/null 2>&1 || true
fi

log "Merging into $MAIN as context '$KUBE_CONTEXT'"
KUBECONFIG="$MAIN:$PART" kubectl config view --flatten > "$MAIN.merged"
mv "$MAIN.merged" "$MAIN"
chmod 600 "$MAIN"
kubectl config use-context "$KUBE_CONTEXT" >/dev/null
ok "current context: $(kubectl config current-context)"

log "Testing from the host"
kubectl get nodes -o wide
