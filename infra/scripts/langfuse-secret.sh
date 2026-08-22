#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# langfuse-secret.sh — create the ONE Kubernetes Secret that feeds Langfuse and
# all its bundled datastores (layout from langfuse-k8s examples/minimal-installation).
#
# Idempotent and deliberately NON-rotating: if Secret langfuse/langfuse already
# exists it is left untouched — the encryption key and DB passwords must never
# change after the first install or the stored data becomes unreadable.
#
# Inputs from .env (generated and appended there if missing — it is git-ignored):
#   LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY   project API key pair (pk-lf-… / sk-lf-…)
#   LANGFUSE_INIT_USER_EMAIL / _PASSWORD         first UI login (headless init)
# Everything else (salt, encryption key, DB passwords) is random, lives only in
# the Secret, and is never needed outside the cluster.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need openssl
KUBECTL="kubectl --context $KUBE_CONTEXT"
LF_NS="${LF_NS:-langfuse}"
ENV_FILE="$REPO_ROOT/.env"

# ---- 1. make sure the client-facing values exist in .env --------------------
append_env() { # KEY VALUE  — append to .env and export
  printf '%s=%s\n' "$1" "$2" >> "$ENV_FILE"
  export "$1=$2"
  ok "generated $1 → appended to .env"
}
[ -f "$ENV_FILE" ] || { cp "$REPO_ROOT/.env.example" "$ENV_FILE"; warn ".env created from .env.example"; }
[ -n "${LANGFUSE_PUBLIC_KEY:-}" ]        || append_env LANGFUSE_PUBLIC_KEY "pk-lf-$(openssl rand -hex 16)"
[ -n "${LANGFUSE_SECRET_KEY:-}" ]        || append_env LANGFUSE_SECRET_KEY "sk-lf-$(openssl rand -hex 16)"
[ -n "${LANGFUSE_INIT_USER_EMAIL:-}" ]   || append_env LANGFUSE_INIT_USER_EMAIL "admin@asdlc.local"
[ -n "${LANGFUSE_INIT_USER_PASSWORD:-}" ] || append_env LANGFUSE_INIT_USER_PASSWORD "$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-20)"

# ---- 2. the Secret (create once) ---------------------------------------------
$KUBECTL get ns "$LF_NS" >/dev/null 2>&1 || $KUBECTL create ns "$LF_NS" >/dev/null
if $KUBECTL -n "$LF_NS" get secret langfuse >/dev/null 2>&1; then
  ok "Secret $LF_NS/langfuse already exists — not touching it (never rotate)"
  exit 0
fi

pg_pw="$(openssl rand -hex 16)"; ch_pw="$(openssl rand -hex 16)"; redis_pw="$(openssl rand -hex 16)"
s3_user="langfuse"; s3_pw="$(openssl rand -hex 16)"
log "Creating Secret $LF_NS/langfuse"
$KUBECTL -n "$LF_NS" create secret generic langfuse \
  --from-literal=salt="$(openssl rand -hex 16)" \
  --from-literal=encryption-key="$(openssl rand -hex 32)" \
  --from-literal=nextauth-secret="$(openssl rand -base64 32)" \
  --from-literal=postgresql-password="$pg_pw" \
  --from-literal=POSTGRES_USER=postgres \
  --from-literal=POSTGRES_PASSWORD="$pg_pw" \
  --from-literal=POSTGRES_DB=langfuse \
  --from-literal=USERDB_USER=langfuse \
  --from-literal=USERDB_PASSWORD="$pg_pw" \
  --from-literal=clickhouse-password="$ch_pw" \
  --from-literal=redis-password="$redis_pw" \
  --from-literal=default="$redis_pw" \
  --from-literal=s3-user="$s3_user" \
  --from-literal=s3-password="$s3_pw" \
  --from-literal=seaweedfs_s3_config="{\"identities\":[{\"name\":\"$s3_user\",\"credentials\":[{\"accessKey\":\"$s3_user\",\"secretKey\":\"$s3_pw\"}],\"actions\":[\"Admin\",\"Read\",\"Write\",\"List\",\"Tagging\"]}]}" \
  --from-literal=init-public-key="$LANGFUSE_PUBLIC_KEY" \
  --from-literal=init-secret-key="$LANGFUSE_SECRET_KEY" \
  --from-literal=init-user-email="$LANGFUSE_INIT_USER_EMAIL" \
  --from-literal=init-user-password="$LANGFUSE_INIT_USER_PASSWORD" >/dev/null
ok "Secret $LF_NS/langfuse created ($($KUBECTL -n "$LF_NS" get secret langfuse -o jsonpath='{.data}' | jq 'length') keys)"
