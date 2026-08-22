#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# orch-feature.sh — submit a feature request (markdown file) and follow it to its first stop.
#   FILE=requests/add-power-and-sqrt.md   AUTO=1 (skip approvals)   MAX_LOOPS=…
# -----------------------------------------------------------------------------
. "$(dirname "$0")/orch-lib.sh"
FILE="${FILE:?FILE=requests/<name>.md is required}"
[ -f "$FILE" ] || die "no such file: $FILE"
q="source_ref=$(printf '%s' "$FILE" | jq -sRr @uri)"; [ -n "${AUTO:-}" ] && q="$q&auto_approve=true"; [ -n "${MAX_LOOPS:-}" ] && q="$q&max_loops=$MAX_LOOPS"
log "POST $ORCH_URL/features/markdown  ($FILE)"
resp="$(curl -s -m 15 -X POST "$ORCH_URL/features/markdown?$q" -H 'Content-Type: text/markdown' --data-binary "@$FILE")" || die "orchestrator unreachable at $ORCH_URL"
id="$(printf '%s' "$resp" | jq -r '.id // empty')"
[ -n "$id" ] || die "unexpected response: $resp"
ok "feature task $id accepted (pipeline $(printf '%s' "$resp" | jq -r .pipeline))"
follow_task "$id"
