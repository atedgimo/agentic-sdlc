#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# kagent-install.sh — install/upgrade kagent on the cluster via Helm.
#
#   1. namespace NS
#   2. provider Secrets built from .env — only for keys that are set:
#        kagent-gemini      GOOGLE_API_KEY      (default ModelConfig)
#        kagent-openrouter  OPENROUTER_API_KEY  (optional)
#        kagent-anthropic   ANTHROPIC_API_KEY   (later)
#      The Secret holds the key; ModelConfig CRDs only *reference* it, so
#      nothing secret ever lands in git.
#   3. helm upgrade --install  kagent-crds  then  kagent  (OCI charts),
#      values from infra/kagent/values.yaml, optional --version KAGENT_VERSION
#
# Everything here is idempotent (apply-style Secrets, helm upgrade --install).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need helm
KUBECTL="kubectl --context $KUBE_CONTEXT"
HELM="helm --kube-context $KUBE_CONTEXT"
VALUES="$REPO_ROOT/infra/kagent/values.yaml"
CHART_REPO="oci://ghcr.io/kagent-dev/kagent/helm"

$KUBECTL cluster-info >/dev/null 2>&1 || die "cluster '$KUBE_CONTEXT' unreachable — run 'make kubeconfig'"

# ---- 1. namespace ------------------------------------------------------------
$KUBECTL get ns "$NS" >/dev/null 2>&1 || $KUBECTL create ns "$NS" >/dev/null
ok "namespace '$NS'"

# ---- 2. secrets from .env ------------------------------------------------------
mk_secret() { # <secret-name> <key-name> <value>
  $KUBECTL -n "$NS" create secret generic "$1" --from-literal "$2=$3" --dry-run=client -o yaml \
    | $KUBECTL apply -f - >/dev/null
  ok "Secret $1 ($2)"
}
if [ -n "${GOOGLE_API_KEY:-}" ]; then mk_secret kagent-gemini GOOGLE_API_KEY "$GOOGLE_API_KEY"
else warn "GOOGLE_API_KEY not set — Secret 'kagent-gemini' NOT created; add it to .env and re-run 'make kagent-install'"; fi
[ -n "${OPENROUTER_API_KEY:-}" ] && mk_secret kagent-openrouter OPENROUTER_API_KEY "$OPENROUTER_API_KEY"
[ -n "${ANTHROPIC_API_KEY:-}"  ] && mk_secret kagent-anthropic  ANTHROPIC_API_KEY  "$ANTHROPIC_API_KEY"

# ---- 3. helm --------------------------------------------------------------------
VER=()
[ -n "$KAGENT_VERSION" ] && VER=(--version "$KAGENT_VERSION")
log "Installing kagent CRDs${KAGENT_VERSION:+ $KAGENT_VERSION}"
$HELM upgrade --install kagent-crds "$CHART_REPO/kagent-crds" -n "$NS" ${VER[@]+"${VER[@]}"}
log "Installing kagent${KAGENT_VERSION:+ $KAGENT_VERSION} with $VALUES"
$HELM upgrade --install kagent "$CHART_REPO/kagent" -n "$NS" -f "$VALUES" ${VER[@]+"${VER[@]}"} --wait --timeout 10m

echo
$KUBECTL -n "$NS" get pods
echo
$KUBECTL get crd | grep kagent.dev || true
echo
ok "kagent installed — chart: $($HELM -n "$NS" list -o json | jq -r '.[] | select(.name=="kagent") | .chart')  (pin it with KAGENT_VERSION)"
