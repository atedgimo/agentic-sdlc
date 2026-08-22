#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# orch-db-secret.sh — the ONE Secret that feeds the orchestrator's Postgres
# (groundhog2k/postgres subchart) and the orchestrator itself:
#
#   asdlc/orchestrator-postgres
#     POSTGRES_USER / POSTGRES_PASSWORD   superuser (used by the chart's init)
#     POSTGRES_DB                         application database
#     USERDB_USER / USERDB_PASSWORD       application user → PGUSER/PGPASSWORD in the orchestrator
#
# Created once, never rotated (the data directory is initialised with these
# credentials). Re-running is a no-op when the Secret exists.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need openssl
KUBECTL="kubectl --context $KUBE_CONTEXT"
ORCH_NS="${ORCH_NS:-asdlc}"
$KUBECTL get ns "$ORCH_NS" >/dev/null 2>&1 || $KUBECTL create ns "$ORCH_NS" >/dev/null
if $KUBECTL -n "$ORCH_NS" get secret orchestrator-postgres >/dev/null 2>&1; then
  ok "Secret $ORCH_NS/orchestrator-postgres already exists — not touching it (never rotate)"
  exit 0
fi
log "Creating Secret $ORCH_NS/orchestrator-postgres"
$KUBECTL -n "$ORCH_NS" create secret generic orchestrator-postgres \
  --from-literal=POSTGRES_USER=postgres \
  --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 16)" \
  --from-literal=POSTGRES_DB=asdlc \
  --from-literal=USERDB_USER=asdlc \
  --from-literal=USERDB_PASSWORD="$(openssl rand -hex 16)" >/dev/null
ok "Secret $ORCH_NS/orchestrator-postgres created"
