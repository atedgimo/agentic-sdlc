#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# cluster-creds.sh — the credentials an evaluation run needs, read from the cluster at run time (step 12).
#
# Used by the eval-gate workflow on the self-hosted runner (nothing is stored in GitHub):
#   Secret asdlc/langfuse-keys          → LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY (score push), LANGFUSE_BASE_URL (VM NodePort)
#   Secret kagent/kagent-google-creds   → credentials.json → $RUNNER_TEMP/vertex-sa.json → VERTEX_SA_KEY_FILE, GCP_PROJECT (its project_id)
# Inside a GitHub job the values go to $GITHUB_ENV with ::add-mask:: on the secrets; elsewhere `export` lines are printed
# (eval "$(infra/scripts/cluster-creds.sh)"). Nothing is echoed in clear.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need jq
KUBECTL="kubectl --context $KUBE_CONTEXT"
: "${ORCH_NS:=asdlc}"
VM_IP="${VM_IP:-$(vm_ip 2>/dev/null || true)}"
tmp="${RUNNER_TEMP:-${TMPDIR:-/tmp}}"

emit() {  # emit NAME VALUE [secret]
  local name="$1" value="$2" secret="${3:-}"
  [ -n "$value" ] || return 0
  if [ -n "${GITHUB_ENV:-}" ]; then
    [ -n "$secret" ] && echo "::add-mask::$value"
    echo "$name=$value" >> "$GITHUB_ENV"
  else
    printf 'export %s=%q\n' "$name" "$value"
  fi
}

pk="$($KUBECTL -n "$ORCH_NS" get secret langfuse-keys -o jsonpath='{.data.LANGFUSE_PUBLIC_KEY}' 2>/dev/null | base64 -d || true)"
sk="$($KUBECTL -n "$ORCH_NS" get secret langfuse-keys -o jsonpath='{.data.LANGFUSE_SECRET_KEY}' 2>/dev/null | base64 -d || true)"
emit LANGFUSE_PUBLIC_KEY "$pk" secret
emit LANGFUSE_SECRET_KEY "$sk" secret
[ -n "$VM_IP" ] && emit LANGFUSE_BASE_URL "http://$VM_IP:30300" && emit LANGFUSE_PUBLIC_URL "http://$VM_IP:30300"

sa="$tmp/vertex-sa.json"
if $KUBECTL -n "$NS" get secret kagent-google-creds -o jsonpath='{.data.credentials\.json}' 2>/dev/null | base64 -d > "$sa" && [ -s "$sa" ]; then
  chmod 600 "$sa"
  emit VERTEX_SA_KEY_FILE "$sa"
  emit GCP_PROJECT "$(jq -r '.project_id // empty' "$sa")"
  [ -n "${GITHUB_ENV:-}" ] && echo "::add-mask::$(jq -r '.private_key_id // empty' "$sa")"
else
  rm -f "$sa"
  echo "warning: no kagent-google-creds Secret — the judge will be unavailable (JUDGE=none)" >&2
fi
emit VERTEX_LOCATION "${VERTEX_LOCATION:-us-central1}"
[ -n "${GITHUB_ENV:-}" ] && echo "credentials loaded from the cluster: langfuse=$([ -n "$pk" ] && echo yes || echo no), vertex=$([ -s "$sa" ] && echo yes || echo no)" || true
