#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# langfuse-otel-secret.sh — let kagent agent pods export OpenTelemetry straight
# into Langfuse.
#
# Langfuse's OTLP endpoint (/api/public/otel) is HTTP-only and wants
#   Authorization: Basic base64("<public-key>:<secret-key>")
# kagent's chart can only configure a gRPC exporter without headers, so instead
# each Agent sets OTEL_* env vars itself (agents/coder/agent.yaml) and reads the
# header from this Secret:
#   kagent/langfuse-otel  →  OTEL_EXPORTER_OTLP_HEADERS
# Re-run after changing the Langfuse keys; `make coder-apply` restarts the agent.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl
KUBECTL="kubectl --context $KUBE_CONTEXT"
[ -n "${LANGFUSE_PUBLIC_KEY:-}" ] && [ -n "${LANGFUSE_SECRET_KEY:-}" ] \
  || die "LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY missing in .env — run 'make langfuse-install' first"

auth="$(printf '%s:%s' "$LANGFUSE_PUBLIC_KEY" "$LANGFUSE_SECRET_KEY" | base64 | tr -d '\n')"
headers="Authorization=Basic ${auth},x-langfuse-ingestion-version=4"
$KUBECTL -n "$NS" create secret generic langfuse-otel \
  --from-literal=OTEL_EXPORTER_OTLP_HEADERS="$headers" \
  --dry-run=client -o yaml | $KUBECTL apply -f - >/dev/null
ok "Secret $NS/langfuse-otel (OTEL_EXPORTER_OTLP_HEADERS) up to date"
