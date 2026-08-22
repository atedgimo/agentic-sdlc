#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# langfuse-keys-secret.sh — give our own components (orchestrator, later UI) the
# Langfuse project keys as Secret asdlc/langfuse-keys.
#
#   LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY  from .env (created by make langfuse-install)
#   LANGFUSE_PUBLIC_URL                        http://<vm-ip>:30300 — the clickable UI address
#                                              the orchestrator puts into task.trace_url
# Idempotent (apply-style). Re-run after the keys or the VM IP change.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl
KUBECTL="kubectl --context $KUBE_CONTEXT"
ORCH_NS="${ORCH_NS:-asdlc}"
[ -n "${LANGFUSE_PUBLIC_KEY:-}" ] && [ -n "${LANGFUSE_SECRET_KEY:-}" ] \
  || die "LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY missing in .env — run 'make langfuse-install' first"
$KUBECTL get ns "$ORCH_NS" >/dev/null 2>&1 || $KUBECTL create ns "$ORCH_NS" >/dev/null
$KUBECTL -n "$ORCH_NS" create secret generic langfuse-keys \
  --from-literal=LANGFUSE_PUBLIC_KEY="$LANGFUSE_PUBLIC_KEY" \
  --from-literal=LANGFUSE_SECRET_KEY="$LANGFUSE_SECRET_KEY" \
  --from-literal=LANGFUSE_PUBLIC_URL="http://$(vm_ip):${LF_NODEPORT:-30300}" \
  --dry-run=client -o yaml | $KUBECTL apply -f - >/dev/null
ok "Secret $ORCH_NS/langfuse-keys up to date"
