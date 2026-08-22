#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# check-tools.sh — verify the host has the thin clients this repo needs and
# that .env carries the API keys the cluster will need.
#
# Fails only on missing *tools*. Missing API keys are warned about, because
# everything up to the smoke test can be built without them.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"

log "Host tools"
missing=0
for t in multipass kubectl helm jq; do
  if command -v "$t" >/dev/null 2>&1; then ok "$t  ($(command -v "$t"))"; else warn "$t is missing"; missing=1; fi
done
if command -v kagent >/dev/null 2>&1; then ok "kagent CLI ($(command -v kagent))"
else warn "kagent CLI missing — 'make kagent-cli' installs it via Homebrew"; fi

log "Versions"
echo "  multipass $(multipass version 2>/dev/null | head -1 | awk '{print $2}')"
echo "  kubectl   $(kubectl version --client 2>/dev/null | head -1 | awk '{print $3}')"
echo "  helm      $(helm version --short 2>/dev/null)"
echo "  make      $(make --version 2>/dev/null | head -1)"

log "Secrets (.env)"
if [ -f "$REPO_ROOT/.env" ]; then ok ".env found"; else warn ".env not found — 'cp .env.example .env' and fill GOOGLE_API_KEY"; fi
if [ -n "${GOOGLE_API_KEY:-}" ];     then ok "GOOGLE_API_KEY set";     else warn "GOOGLE_API_KEY not set — Gemini Secret/smoke test will wait for it"; fi
if [ -n "${OPENROUTER_API_KEY:-}" ]; then ok "OPENROUTER_API_KEY set"; else echo "    OPENROUTER_API_KEY not set (optional)"; fi
if [ -n "${ANTHROPIC_API_KEY:-}" ];  then ok "ANTHROPIC_API_KEY set";  else echo "    ANTHROPIC_API_KEY not set (later)"; fi

[ "$missing" -eq 0 ] || die "install the missing tools, then re-run 'make check-tools'"
ok "host is ready"
