#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# langfuse-install.sh — self-hosted Langfuse on the local k3s, dev mode (no HA).
#
#   1. cert-manager          (the ClickHouse operator needs it for its certificates)
#   2. clickhouse-operator   (renders our ClickHouseCluster / KeeperCluster CRs)
#      + wait for both CRD sets to be Established
#   3. Secret langfuse/langfuse   (langfuse-secret.sh — created once, never rotated)
#   4. helm repo add langfuse + helm upgrade --install with infra/langfuse/values.yaml
#      (single replica everything, tiny PVCs, trimmed requests; NEXTAUTH_URL = VM IP:30300)
#   5. bounded waits per component with visible progress — the FIRST boot runs
#      ClickHouse migrations, so langfuse-web restarting a few times is normal.
#
# Versions are pinned to what the chart's README documents for 2.0.0.
# Everything is idempotent: re-running upgrades in place.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need helm; need jq
require_vm
KUBECTL="kubectl --context $KUBE_CONTEXT"
HELM="helm --kube-context $KUBE_CONTEXT"
LF_NS="${LF_NS:-langfuse}"
LF_CHART_VERSION="${LF_CHART_VERSION:-2.0.0}"
CERT_MANAGER_VERSION="${CERT_MANAGER_VERSION:-v1.20.2}"
CH_OPERATOR_VERSION="${CH_OPERATOR_VERSION:-0.0.5}"
LF_NODEPORT="${LF_NODEPORT:-30300}"
LF_URL="http://$(vm_ip):$LF_NODEPORT"

# ---- 1. cert-manager ---------------------------------------------------------
log "cert-manager $CERT_MANAGER_VERSION (namespace cert-manager)"
$HELM upgrade --install cert-manager oci://quay.io/jetstack/charts/cert-manager \
  --version "$CERT_MANAGER_VERSION" --namespace cert-manager --create-namespace \
  --set crds.enabled=true --wait --timeout 3m >/dev/null
$KUBECTL wait --for=condition=Established crd/certificates.cert-manager.io crd/issuers.cert-manager.io --timeout=120s >/dev/null
ok "cert-manager ready"

# ---- 2. clickhouse-operator ----------------------------------------------------
log "clickhouse-operator $CH_OPERATOR_VERSION (namespace clickhouse-operator)"
$HELM upgrade --install clickhouse-operator oci://ghcr.io/clickhouse/clickhouse-operator-helm \
  --version "$CH_OPERATOR_VERSION" --namespace clickhouse-operator --create-namespace --wait --timeout 3m >/dev/null
$KUBECTL wait --for=condition=Established crd/clickhouseclusters.clickhouse.com crd/keeperclusters.clickhouse.com --timeout=120s >/dev/null
ok "clickhouse-operator ready"

# ---- 3. secret -------------------------------------------------------------------
LF_NS="$LF_NS" "$(dirname "$0")/langfuse-secret.sh"

# ---- 4. langfuse chart -------------------------------------------------------------
log "Langfuse chart $LF_CHART_VERSION → namespace $LF_NS (UI will be $LF_URL)"
$HELM repo add langfuse https://langfuse.github.io/langfuse-k8s >/dev/null 2>&1 || true
$HELM repo update langfuse >/dev/null
# Chart quirk (2.0.0): with salt/encryptionKey/nextauth.secret all provided via secretKeyRef the
# chart still renders an EMPTY Secret "langfuse-app" (resource-policy: keep). On the next upgrade
# its `lookup` hits `index $existing.data` on nil and the upgrade fails. The empty Secret carries
# nothing (pods read our `langfuse` Secret), so dropping it before each upgrade is safe.
$KUBECTL -n "$LF_NS" delete secret langfuse-app --ignore-not-found >/dev/null
$HELM upgrade --install langfuse langfuse/langfuse --version "$LF_CHART_VERSION" -n "$LF_NS" \
  -f "$REPO_ROOT/infra/langfuse/values.yaml" \
  --set langfuse.nextauth.url="$LF_URL" \
  --set langfuse.web.service.nodePort="$LF_NODEPORT" >/dev/null
ok "helm release 'langfuse' applied"

# ---- 5. waits (bounded, visible) ----------------------------------------------------
wait_sts() { # name timeout
  $KUBECTL -n "$LF_NS" get statefulset "$1" >/dev/null 2>&1 || { warn "statefulset $1 not found (yet)"; return 0; }
  $KUBECTL -n "$LF_NS" rollout status statefulset/"$1" --timeout="$2" 2>&1 | tail -1
}
wait_deploy() { $KUBECTL -n "$LF_NS" rollout status deploy/"$1" --timeout="$2" 2>&1 | tail -1; }

log "Waiting for datastores (≤ 5 min each)"
for s in $($KUBECTL -n "$LF_NS" get statefulset -o name | sed 's#statefulset.apps/##'); do printf '  %-32s ' "$s"; wait_sts "$s" 5m; done
log "Waiting for Langfuse web + worker (≤ 8 min — first boot runs ClickHouse migrations)"
printf '  %-32s ' langfuse-web;    wait_deploy langfuse-web 8m
printf '  %-32s ' langfuse-worker; wait_deploy langfuse-worker 5m

echo
$KUBECTL -n "$LF_NS" get pods
echo
$KUBECTL -n "$LF_NS" get pvc
echo
ok "Langfuse is up: $LF_URL  (login: LANGFUSE_INIT_USER_EMAIL / LANGFUSE_INIT_USER_PASSWORD from .env)"
