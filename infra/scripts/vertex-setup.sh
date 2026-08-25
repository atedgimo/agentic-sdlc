#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# vertex-setup.sh — Gemini on Vertex AI, paid by the GCP trial credit (step 6).
#
# Creates (idempotently) everything kagent needs to call Vertex AI, in a dedicated
# GCP project. EVERY mutating gcloud command is printed first and only runs with
# CONFIRM=yes (make vertex-setup CONFIRM=yes) — these are real changes to your
# Google Cloud account:
#   1. project  GCP_PROJECT            (created if missing)
#   2. billing  GCP_BILLING_ACCOUNT    linked to the project
#   3. API      aiplatform.googleapis.com enabled
#   4. SA       asdlc-agents@<project> with roles/aiplatform.user
#   5. key      JSON key → VERTEX_SA_KEY_FILE (outside the repo, chmod 600)
# Values come from .env (GCP_PROJECT, GCP_BILLING_ACCOUNT, VERTEX_LOCATION, VERTEX_MODEL,
# VERTEX_SA_KEY_FILE); a missing GCP_PROJECT is generated and appended to .env.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need gcloud
ENV_FILE="$REPO_ROOT/.env"
[ -f "$ENV_FILE" ] || cp "$REPO_ROOT/.env.example" "$ENV_FILE"
: "${GCP_BILLING_ACCOUNT:?GCP_BILLING_ACCOUNT missing in .env (Console → Billing → account id)}"
: "${VERTEX_LOCATION:=us-central1}"
: "${VERTEX_MODEL:=gemini-3.5-flash-lite}"
: "${VERTEX_SA_KEY_FILE:=$HOME/.config/asdlc/vertex-sa.json}"
VERTEX_SA_KEY_FILE="${VERTEX_SA_KEY_FILE/#\~/$HOME}"
if [ -z "${GCP_PROJECT:-}" ]; then
  GCP_PROJECT="asdlc-$(date +%y%m%d)-$(openssl rand -hex 2)"
  printf 'GCP_PROJECT=%s\n' "$GCP_PROJECT" >> "$ENV_FILE"; ok "generated GCP_PROJECT=$GCP_PROJECT → appended to .env"
fi
for k in GCP_BILLING_ACCOUNT VERTEX_LOCATION VERTEX_MODEL VERTEX_SA_KEY_FILE; do
  grep -q "^$k=" "$ENV_FILE" || printf '%s=%s\n' "$k" "${!k}" >> "$ENV_FILE"
done
SA="asdlc-agents@$GCP_PROJECT.iam.gserviceaccount.com"

run() { # print, then run only with CONFIRM=yes
  echo; printf '  \033[1m$ %s\033[0m\n' "$*"
  if [ "${CONFIRM:-}" != "yes" ]; then warn "not run (set CONFIRM=yes to execute)"; return 1; fi
  "$@"
}

log "1/5 project $GCP_PROJECT"
if gcloud projects describe "$GCP_PROJECT" >/dev/null 2>&1; then ok "exists"; else run gcloud projects create "$GCP_PROJECT" --name="ASDLC agents" || exit 2; fi

log "2/5 billing account $GCP_BILLING_ACCOUNT"
if [ "$(gcloud billing projects describe "$GCP_PROJECT" --format='value(billingEnabled)' 2>/dev/null)" = "True" ]; then ok "linked"; else run gcloud billing projects link "$GCP_PROJECT" --billing-account "$GCP_BILLING_ACCOUNT" || exit 2; fi

log "3/5 Vertex AI API"
if gcloud services list --enabled --project "$GCP_PROJECT" --filter='config.name:aiplatform.googleapis.com' --format='value(config.name)' 2>/dev/null | grep -q aiplatform; then ok "enabled"; else run gcloud services enable aiplatform.googleapis.com --project "$GCP_PROJECT" || exit 2; fi

log "4/5 service account $SA (roles/aiplatform.user)"
if gcloud iam service-accounts describe "$SA" --project "$GCP_PROJECT" >/dev/null 2>&1; then ok "exists"; else run gcloud iam service-accounts create asdlc-agents --project "$GCP_PROJECT" --display-name "ASDLC agents (kagent)" || exit 2; fi
if gcloud projects get-iam-policy "$GCP_PROJECT" --flatten='bindings[].members' --filter="bindings.role:roles/aiplatform.user AND bindings.members:serviceAccount:$SA" --format='value(bindings.role)' 2>/dev/null | grep -q aiplatform; then ok "role bound"; else run gcloud projects add-iam-policy-binding "$GCP_PROJECT" --member "serviceAccount:$SA" --role roles/aiplatform.user --condition=None --quiet >/dev/null || exit 2; fi

log "5/5 key file $VERTEX_SA_KEY_FILE"
if [ -s "$VERTEX_SA_KEY_FILE" ]; then ok "exists (not re-created; delete it to rotate)"; else
  mkdir -p "$(dirname "$VERTEX_SA_KEY_FILE")"
  run gcloud iam service-accounts keys create "$VERTEX_SA_KEY_FILE" --iam-account "$SA" --project "$GCP_PROJECT" || exit 2
  chmod 600 "$VERTEX_SA_KEY_FILE"
fi
ok "Vertex ready: project=$GCP_PROJECT location=$VERTEX_LOCATION model=$VERTEX_MODEL → next: make vertex-secret"
