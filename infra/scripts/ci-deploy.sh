#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# ci-deploy.sh — roll the cluster to IMAGE_TAG (step 12; the deploy job of .github/workflows/ci.yml, also `make ci-deploy`).
#   orchestrator  helm upgrade --install orchestrator/chart --set image.tag=$IMAGE_TAG (--wait ≤ 5 min)
#   ui            helm upgrade --install ui/chart           --set image.tag=$IMAGE_TAG (--wait ≤ 3 min)
#   toolserver    kubectl kustomize toolserver/k8s with the image tag rewritten, then rollout status
#   agents        kubectl apply -f agents/*/ and wait until Ready
# Images must already be in the node (make ci-import). The cluster's Secrets (langfuse-keys, orchestrator-postgres,
# asdlc-target-repo, kagent-google-creds) are created once from the Mac (`make orch-deploy`, `make repo-secret`, …) and are
# not touched here. Works from the Mac (KUBE_CONTEXT=asdlc) and inside the VM (KUBE_CONTEXT=default).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need helm
: "${IMAGE_TAG:?IMAGE_TAG=sha-<7> is required}"
: "${ORCH_NS:=asdlc}"; : "${UI_NS:=asdlc}"
KUBECTL="kubectl --context $KUBE_CONTEXT"
HELM="helm --kube-context $KUBE_CONTEXT"
cd "$REPO_ROOT"
for n in toolserver orchestrator ui; do
  $KUBECTL get nodes >/dev/null || die "cluster unreachable (context $KUBE_CONTEXT)"
done

log "orchestrator → asdlc/orchestrator:$IMAGE_TAG"
$HELM dependency update orchestrator/chart >/dev/null
$HELM upgrade --install orchestrator orchestrator/chart -n "$ORCH_NS" --create-namespace \
  --set image.repository=asdlc/orchestrator --set image.tag="$IMAGE_TAG" --wait --timeout 5m >/dev/null
ok "orchestrator revision $($HELM -n "$ORCH_NS" history orchestrator --max 1 -o json | jq -r '.[0].revision')"

log "ui → asdlc/ui:$IMAGE_TAG"
$HELM upgrade --install asdlc-ui ui/chart -n "$UI_NS" --create-namespace \
  --set image.repository=asdlc/ui --set image.tag="$IMAGE_TAG" --wait --timeout 3m >/dev/null
ok "ui revision $($HELM -n "$UI_NS" history asdlc-ui --max 1 -o json | jq -r '.[0].revision')"

log "toolserver → asdlc/toolserver:$IMAGE_TAG"
$KUBECTL kustomize toolserver/k8s | sed -E "s#(image: asdlc/toolserver):[A-Za-z0-9._-]+#\1:$IMAGE_TAG#" | $KUBECTL apply -f - >/dev/null
$KUBECTL -n "$NS" rollout status deploy/toolserver --timeout=240s | tail -1

log "agents"
$KUBECTL apply -f agents/coder/ -f agents/testing/ -f agents/pdm/ -f agents/architect/ -f agents/techlead/ >/dev/null
for a in coder testing pdm architect techlead; do $KUBECTL -n "$NS" wait --for=condition=Ready "agent/$a" --timeout=180s >/dev/null && printf '  %-10s Ready\n' "$a"; done
ok "cluster on $IMAGE_TAG"
