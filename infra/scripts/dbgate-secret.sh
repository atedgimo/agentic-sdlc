#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# dbgate-secret.sh — one Secret with every connection DbGate should open:
#
#   asdlc/dbgate-connections  →  CONNECTIONS + LABEL_/SERVER_/PORT_/USER_/PASSWORD_/DATABASE_/ENGINE_ per id
#
#   kagent-pg   kagent's bundled Postgres     (kagent/kagent-postgresql: POSTGRES_PASSWORD; user/db kagent)
#   langfuse-pg Langfuse Postgres             (langfuse/langfuse: USERDB_USER/USERDB_PASSWORD/POSTGRES_DB)
#   asdlc-pg    orchestrator Postgres         (asdlc/orchestrator-postgres: USERDB_*/POSTGRES_DB)
#   valkey      Langfuse Valkey (Redis API)   (langfuse/langfuse: redis-password, ACL user "default")
#   clickhouse  Langfuse ClickHouse (HTTP)    (langfuse/langfuse: clickhouse-password, user default)
#
# Derived from the source Secrets every time it runs (apply-style), so it is safe
# to re-run after any of them change. Read-only on everything else.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl
KUBECTL="kubectl --context $KUBE_CONTEXT"
ORCH_NS="${ORCH_NS:-asdlc}"
sec() { $KUBECTL -n "$1" get secret "$2" -o jsonpath="{.data.$3}" 2>/dev/null | base64 -d; } # ns secret key

kagent_pw="$(sec kagent kagent-postgresql POSTGRES_PASSWORD)"
lf_user="$(sec langfuse langfuse USERDB_USER)";  lf_pw="$(sec langfuse langfuse USERDB_PASSWORD)"; lf_db="$(sec langfuse langfuse POSTGRES_DB)"
lf_redis="$(sec langfuse langfuse redis-password)"; lf_ch="$(sec langfuse langfuse clickhouse-password)"
o_user="$(sec asdlc orchestrator-postgres USERDB_USER)"; o_pw="$(sec asdlc orchestrator-postgres USERDB_PASSWORD)"; o_db="$(sec asdlc orchestrator-postgres POSTGRES_DB)"
for v in kagent_pw lf_user lf_pw lf_db lf_redis lf_ch o_user o_pw o_db; do [ -n "${!v}" ] || die "could not read $v from the source Secrets (is everything deployed?)"; done

$KUBECTL get ns "$ORCH_NS" >/dev/null 2>&1 || $KUBECTL create ns "$ORCH_NS" >/dev/null
$KUBECTL -n "$ORCH_NS" create secret generic dbgate-connections \
  --from-literal=CONNECTIONS='asdlc-pg,kagent-pg,langfuse-pg,valkey,clickhouse' \
  --from-literal=LABEL_asdlc-pg='orchestrator Postgres (asdlc)' \
  --from-literal=SERVER_asdlc-pg='orchestrator-postgres.asdlc.svc.cluster.local' --from-literal=PORT_asdlc-pg='5432' \
  --from-literal=USER_asdlc-pg="$o_user" --from-literal=PASSWORD_asdlc-pg="$o_pw" --from-literal=DATABASE_asdlc-pg="$o_db" \
  --from-literal=ENGINE_asdlc-pg='postgres@dbgate-plugin-postgres' \
  --from-literal=LABEL_kagent-pg='kagent Postgres (sessions, tasks)' \
  --from-literal=SERVER_kagent-pg='kagent-postgresql.kagent.svc.cluster.local' --from-literal=PORT_kagent-pg='5432' \
  --from-literal=USER_kagent-pg='kagent' --from-literal=PASSWORD_kagent-pg="$kagent_pw" --from-literal=DATABASE_kagent-pg='kagent' \
  --from-literal=ENGINE_kagent-pg='postgres@dbgate-plugin-postgres' \
  --from-literal=LABEL_langfuse-pg='Langfuse Postgres (projects, prompts)' \
  --from-literal=SERVER_langfuse-pg='langfuse-postgresql.langfuse.svc.cluster.local' --from-literal=PORT_langfuse-pg='5432' \
  --from-literal=USER_langfuse-pg="$lf_user" --from-literal=PASSWORD_langfuse-pg="$lf_pw" --from-literal=DATABASE_langfuse-pg="$lf_db" \
  --from-literal=ENGINE_langfuse-pg='postgres@dbgate-plugin-postgres' \
  --from-literal=LABEL_valkey='Langfuse Valkey (Redis: queues, cache)' \
  --from-literal=SERVER_valkey='langfuse-redis.langfuse.svc.cluster.local' --from-literal=PORT_valkey='6379' \
  --from-literal=USER_valkey='default' --from-literal=PASSWORD_valkey="$lf_redis" \
  --from-literal=ENGINE_valkey='redis@dbgate-plugin-redis' \
  --from-literal=LABEL_clickhouse='Langfuse ClickHouse (traces, observations)' \
  --from-literal=SERVER_clickhouse='langfuse-clickhouse-headless.langfuse.svc.cluster.local' --from-literal=PORT_clickhouse='8123' \
  --from-literal=USER_clickhouse='default' --from-literal=PASSWORD_clickhouse="$lf_ch" --from-literal=DATABASE_clickhouse='default' \
  --from-literal=ENGINE_clickhouse='clickhouse@dbgate-plugin-clickhouse' \
  --dry-run=client -o yaml | $KUBECTL apply -f - >/dev/null
ok "Secret $ORCH_NS/dbgate-connections: 5 connections (3× Postgres, Valkey, ClickHouse)"
