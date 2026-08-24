#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# vertex-secret.sh — the kagent side of Vertex AI:
#   Secret kagent/kagent-google-creds (key credentials.json = the SA key file)
#   ModelConfig gemini-vertex (rendered into infra/k8s-manifests/modelconfig-gemini-vertex.yaml and applied)
# Re-runnable; the manifest is committed (project id is not secret, the key never enters the repo).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl
KUBECTL="kubectl --context $KUBE_CONTEXT"
: "${VERTEX_LOCATION:=us-central1}"; : "${VERTEX_MODEL:=gemini-3.5-flash-lite}"
[ -n "${GCP_PROJECT:-}" ] || die "GCP_PROJECT missing in .env — run 'make vertex-setup CONFIRM=yes'"
KEY="${VERTEX_SA_KEY_FILE:-$HOME/.config/asdlc/vertex-sa.json}"; KEY="${KEY/#\~/$HOME}"
[ -s "$KEY" ] || die "key file $KEY missing — run 'make vertex-setup CONFIRM=yes'"
$KUBECTL get ns "$NS" >/dev/null 2>&1 || $KUBECTL create ns "$NS" >/dev/null
$KUBECTL -n "$NS" create secret generic kagent-google-creds --from-file=credentials.json="$KEY" --dry-run=client -o yaml | $KUBECTL apply -f - >/dev/null
ok "Secret $NS/kagent-google-creds up to date"
# Step 13: the umbrella chart renders the ModelConfig per environment — SECRET_ONLY=1 stops here.
[ -n "${SECRET_ONLY:-}" ] && exit 0
MANIFEST="$REPO_ROOT/infra/k8s-manifests/modelconfig-gemini-vertex.yaml"
cat > "$MANIFEST" <<YAML
# Gemini on Vertex AI (step 6) — paid by the GCP trial credit instead of the AI Studio free tier.
# Rendered by infra/scripts/vertex-secret.sh from .env (GCP_PROJECT / VERTEX_LOCATION / VERTEX_MODEL);
# credentials = Secret kagent-google-creds (service-account JSON key, never in git).
# Switching an agent between free tier and Vertex = its \`modelConfig:\` field (gemini-flash-lite ↔ gemini-vertex).
apiVersion: kagent.dev/v1alpha2
kind: ModelConfig
metadata:
  name: gemini-vertex
  namespace: kagent
spec:
  provider: GeminiVertexAI
  model: $VERTEX_MODEL
  apiKeySecret: kagent-google-creds
  apiKeySecretKey: credentials.json
  geminiVertexAI:
    projectID: $GCP_PROJECT
    location: $VERTEX_LOCATION
YAML
$KUBECTL apply -f "$MANIFEST" >/dev/null && ok "ModelConfig gemini-vertex ($VERTEX_MODEL @ $GCP_PROJECT/$VERTEX_LOCATION)"
