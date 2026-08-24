#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# asdlc-migrate.sh — one-time move of PROD onto the umbrella chart (step 13), keeping the task history.
#
#   1. helm uninstall the old releases `orchestrator` and `asdlc-ui` (their PVCs carry helm.sh/resource-policy: keep)
#   2. delete the pre-umbrella objects in ns kagent: the five agents, MCPServer toolserver, PVC coder-workspace
#      (ModelConfig gemini-vertex and the Secrets STAY — the `hello` smoke agent still uses them)
#   3. adopt the kept PVC orchestrator-state into the new release (meta.helm.sh annotations — the step-4 trick);
#      Postgres needs nothing: its PVC data-orchestrator-postgres-0 belongs to the StatefulSet, and the umbrella
#      renders the same StatefulSet name (fullnameOverride orchestrator-postgres)
#   4. make asdlc-secrets ENV=prod  +  make asdlc-deploy ENV=prod TAG=$TAG
#   5. verify: /healthz answers with the OLD task count, the board serves, agents Ready in ns asdlc
#
#   TAG=sha-<7> required (images must be in the node — make ci-build ci-import IMAGE_TAG=…) · CONFIRM=yes required
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need helm; need jq
: "${TAG:?TAG=sha-<7> is required (the images to run in prod)}"
[ "${CONFIRM:-}" = "yes" ] || die "this uninstalls the old prod releases and moves prod onto the umbrella chart — re-run with CONFIRM=yes"
KUBECTL="kubectl --context $KUBE_CONTEXT"
HELM="helm --kube-context $KUBE_CONTEXT"
before="$(curl -s -m 10 "http://$(vm_ip):30084/healthz" | jq -r '.tasks // "?"')"
log "prod task count before: $before"

log "1/5 uninstalling the old releases (PVCs are kept)"
$HELM -n asdlc uninstall orchestrator >/dev/null 2>&1 && ok "release orchestrator removed" || warn "release orchestrator not found"
$HELM -n asdlc uninstall asdlc-ui >/dev/null 2>&1 && ok "release asdlc-ui removed" || warn "release asdlc-ui not found"

log "2/5 removing the pre-umbrella objects from ns kagent (hello + ModelConfig + Secrets stay)"
$KUBECTL -n kagent delete agent coder testing pdm architect techlead --ignore-not-found
$KUBECTL -n kagent delete mcpserver toolserver --ignore-not-found
$KUBECTL -n kagent delete pvc coder-workspace --ignore-not-found --wait=false

log "3/5 adopting the kept state PVC into release asdlc"
if $KUBECTL -n asdlc get pvc orchestrator-state >/dev/null 2>&1; then
  $KUBECTL -n asdlc label pvc orchestrator-state app.kubernetes.io/managed-by=Helm --overwrite >/dev/null
  $KUBECTL -n asdlc annotate pvc orchestrator-state meta.helm.sh/release-name=asdlc meta.helm.sh/release-namespace=asdlc --overwrite >/dev/null
  ok "PVC orchestrator-state adopted"
else
  warn "PVC orchestrator-state not found — a fresh state PVC will be created"
fi

log "4/5 secrets + deploy"
( cd "$REPO_ROOT" && make asdlc-secrets ENV=prod && make asdlc-deploy ENV=prod TAG="$TAG" )

log "5/5 verify"
after="$(curl -s -m 20 "http://$(vm_ip):30084/healthz" | jq -r '.tasks // "?"')"
board="$(curl -s -m 10 -o /dev/null -w '%{http_code}' "http://$(vm_ip):30086/")"
echo "  tasks before: $before   after: $after   board: HTTP $board"
[ "$after" != "?" ] && [ "$after" -ge "${before/\?/0}" ] 2>/dev/null && ok "task history intact" || warn "check the task count by hand"
