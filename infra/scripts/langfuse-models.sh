#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# langfuse-models.sh — teach Langfuse the prices of the models we use, so traces
# show cost. Self-hosted Langfuse 4.4 ships price entries only for Gemini 1.x;
# custom entries (Settings → Models) are matched at ingestion, so run this BEFORE
# the runs you want priced. Idempotent: skips names that already have a custom entry.
# Prices = Vertex AI / Gemini API list prices (USD per token), 2026-08.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need curl; need jq
[ -n "${LANGFUSE_PUBLIC_KEY:-}" ] && [ -n "${LANGFUSE_SECRET_KEY:-}" ] || die "LANGFUSE_* keys missing in .env"
B="${LANGFUSE_URL:-http://$(vm_ip):${LF_NODEPORT:-30300}}"; A="$LANGFUSE_PUBLIC_KEY:$LANGFUSE_SECRET_KEY"
existing="$(curl -s -m 30 -u "$A" "$B/api/public/models?limit=100" | jq -r '.data[] | select(.isLangfuseManaged | not) | .modelName')"
while IFS='|' read -r name inp out; do
  [ -n "$name" ] || continue
  if printf '%s\n' "$existing" | grep -qx "$name"; then ok "$name: custom price exists"; continue; fi
  code=$(jq -nc --arg n "$name" --argjson i "$inp" --argjson o "$out" \
    '{modelName:$n, matchPattern:("(?i)^(" + ($n|gsub("\\.";"\\\\.")) + ")(@[a-zA-Z0-9]+)?$"), unit:"TOKENS", inputPrice:$i, outputPrice:$o}' \
    | curl -s -m 30 -u "$A" -o /tmp/lf-model.json -w '%{http_code}' -X POST "$B/api/public/models" -H 'Content-Type: application/json' -d @-)
  [ "$code" = 200 ] && ok "$name: in \$$inp/token out \$$out/token" || warn "$name: HTTP $code $(jq -r '.message // .error // ""' /tmp/lf-model.json 2>/dev/null | cut -c1-100)"
done <<'MODELS'
gemini-2.5-flash|3e-7|2.5e-6
gemini-2.5-flash-lite|1e-7|4e-7
gemini-3.6-flash|7.5e-7|3.75e-6
gemini-3.5-flash-lite|3e-7|2.5e-6
MODELS
