#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# orch-decide.sh — a human decision on a paused task, then follow it to the next stop.
#   ID=<task id>  DECISION=approve|changes|cancel|retry  COMMENT='...'
# -----------------------------------------------------------------------------
. "$(dirname "$0")/orch-lib.sh"
ID="${ID:?ID=<task id> is required}"; DECISION="${DECISION:?DECISION=approve|changes|cancel|retry}"
body="$(jq -nc --arg d "$DECISION" --arg c "${COMMENT:-}" '{decision:$d} + (if $c != "" then {comment:$c} else {} end)')"
log "POST $ORCH_URL/tasks/$ID/decision  $body"
resp="$(curl -s -m 15 -o /dev/stdout -w '\n%{http_code}' -X POST "$ORCH_URL/tasks/$ID/decision" -H 'Content-Type: application/json' -d "$body")"
code="$(printf '%s' "$resp" | tail -1)"; [ "$code" = 200 ] || die "decision rejected (HTTP $code): $(printf '%s' "$resp" | sed '$d' | jq -r '.detail // .' 2>/dev/null)"
ok "decision recorded: $DECISION"
follow_task "$ID"
