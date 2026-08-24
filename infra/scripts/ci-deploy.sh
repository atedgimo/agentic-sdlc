#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# ci-deploy.sh — roll ONE ASDLC environment to IMAGE_TAG with the umbrella chart (step 13).
#   DEPLOY_ENV=staging (default — what the CI deploy job does on every main push) | prod (make promote)
#   IMAGE_TAG=sha-<7>  images must already be in the node (make ci-import)
# The whole environment is one release: agents, ModelConfig, ToolServer (+PVC), orchestrator (+Postgres), board.
# Secrets come from `make asdlc-secrets ENV=…` (once per environment) and are never touched here.
# Works from the Mac (KUBE_CONTEXT=asdlc) and inside the VM (KUBE_CONTEXT=default).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need helm; need jq
: "${IMAGE_TAG:?IMAGE_TAG=sha-<7> is required}"
DEPLOY_ENV="${DEPLOY_ENV:-staging}"
case "$DEPLOY_ENV" in
  prod)    REL=asdlc;         ENV_NS=asdlc;         OPORT=30084; BPORT=30086 ;;
  staging) REL=asdlc-staging; ENV_NS=asdlc-staging; OPORT=31084; BPORT=31086 ;;
  *) die "DEPLOY_ENV must be staging or prod (got '$DEPLOY_ENV')" ;;
esac
KUBECTL="kubectl --context $KUBE_CONTEXT"
HELM="helm --kube-context $KUBE_CONTEXT"
cd "$REPO_ROOT"
$KUBECTL get nodes >/dev/null || die "cluster unreachable (context $KUBE_CONTEXT)"

log "$DEPLOY_ENV → $REL (ns $ENV_NS) at $IMAGE_TAG"
# innermost chart first: the orchestrator's own postgres dependency is a gitignored .tgz — packaging the umbrella
# before fetching it ships an orchestrator subchart WITHOUT Postgres and helm deletes the StatefulSet (learned live)
$HELM dependency update orchestrator/chart >/dev/null
$HELM dependency update charts/asdlc >/dev/null
$HELM upgrade --install "$REL" charts/asdlc -n "$ENV_NS" --create-namespace \
  -f "envs/$DEPLOY_ENV.yaml" --set "global.imageTag=$IMAGE_TAG" --wait --timeout 8m >/dev/null
ok "$REL revision $($HELM -n "$ENV_NS" history "$REL" --max 1 -o json | jq -r '.[0].revision')"

log "toolserver rollout (the MCPServer controller rolls it after the spec change)"
$KUBECTL -n "$ENV_NS" rollout status deploy/toolserver --timeout=240s | tail -1

log "agents"
for a in coder testing pdm architect techlead; do
  $KUBECTL -n "$ENV_NS" wait --for=condition=Ready "agent/$a" --timeout=240s >/dev/null && printf '  %-10s Ready\n' "$a"
done
ok "$DEPLOY_ENV on $IMAGE_TAG — orchestrator :$OPORT, board :$BPORT"
