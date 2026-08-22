#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# orch-task.sh — submit one task to the orchestrator and follow the loop to the end.
#
#   GOAL       what to achieve (default: the sample-project task)
#   PROJECT    workspace directory (default sample-project)
#   AGENT      run a single agent ad hoc (no gate); empty = the declared pipeline
#   MAX_LOOPS  override the pipeline's max_loops (e.g. 1 for the escalation demo)
#   ORCH_URL   default http://<vm-ip>:30084
#
# POST /tasks → poll GET /tasks/{id} every 2 s, at most 10 minutes (bounded),
# printing each attempt as it finishes; then state, escalation, report, trace URL.
# Exit code: 0 completed, 1 failed/escalated, 2 timeout/unreachable.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need curl; need jq
ORCH_URL="${ORCH_URL:-http://$(vm_ip):30084}"
GOAL="${GOAL:-make all tests in tests/test_calc.py pass by editing calc.py only (do not touch the tests). Run the tests after each change. When they pass, commit with a clear message and report what you changed.}"
PROJECT="${PROJECT:-sample-project}"

body="$(jq -nc --arg g "$GOAL" --arg p "$PROJECT" --arg a "${AGENT:-}" --arg m "${MAX_LOOPS:-}" \
  '{goal:$g, project:$p} + (if $a != "" then {agent:$a} else {} end) + (if $m != "" then {max_loops:($m|tonumber)} else {} end)')"
log "POST $ORCH_URL/tasks  ($(printf '%s' "$body" | jq -c 'del(.goal)'))"
resp="$(printf '%s' "$body" | curl -s -m 15 -X POST "$ORCH_URL/tasks" -H 'Content-Type: application/json' -d @-)" || die "orchestrator unreachable at $ORCH_URL"
id="$(printf '%s' "$resp" | jq -r '.id // empty')"
[ -n "$id" ] || die "unexpected response: $resp"
ok "task $id accepted"

state=""; shown=0
for i in $(seq 1 300); do
  task="$(curl -s -m 10 "$ORCH_URL/tasks/$id")" || true
  state="$(printf '%s' "$task" | jq -r '.state // empty')"
  n="$(printf '%s' "$task" | jq -r '[.attempts[] | select(.finished_at != null)] | length')"
  while [ "${shown:-0}" -lt "${n:-0}" ]; do
    printf '%s' "$task" | jq -r --argjson k "$shown" '.attempts[$k] | "  attempt #\(.n)  \(.step)/\(.agent)  \(.state)  gate=\(.gate.name // "-"):\(if .gate.passed then "✔" else "✘" end)\(if (.gate.reasons // []) | length > 0 then " (" + (.gate.reasons | join("; ") | .[0:160]) + ")" else "" end)  \(.summary.seconds // "-")s\(if .retries > 0 then "  retries=\(.retries)" else "" end)"'
    shown=$((shown + 1))
  done
  case "$state" in completed|failed|escalated) break ;; esac
  sleep 2
done
case "$state" in
  completed|failed|escalated) ;;
  *) die "timed out after 10 min (last state: ${state:-unknown}) — check: make orch-logs" ;;
esac

echo
printf '%s' "$task" | jq -r '
  "  state      : \(.state)   loops=\(.loops)/\(.max_loops)   attempts=\(.attempts|length)",
  (if .escalation then "  escalation : \(.escalation.reason)\n  feedback   : \(.escalation.feedback // "-" | .[0:400])" else empty end),
  "  tokens     : \([.attempts[].summary.usage.total // 0] | add)   tool calls: \([.attempts[].summary.tool_calls // 0] | add)",
  "  error      : \(.attempts[-1].error // "-")",
  "  trace      : \(.attempts[-1].trace_url // "-")",
  "  last report:", (.attempts[-1].report // "-" | split("\n") | map("    " + .) | join("\n"))'
[ "$state" = completed ] && ok "task $id completed" || die "task $id ended: $state"
