#!/usr/bin/env bash
# Shared helpers for the orchestrator CLI scripts (orch-feature.sh, orch-decide.sh).
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need curl; need jq
ORCH_URL="${ORCH_URL:-http://$(vm_ip):30084}"

# follow_task <id> — poll until the task stops (approval / end), printing attempts as they finish.
follow_task() {
  local id="$1" state="" shown i task n
  # only print attempts that finish from now on (earlier ones were shown by the previous command)
  shown="$(curl -s -m 10 "$ORCH_URL/tasks/$id" | jq -r '[.attempts[] | select(.finished_at != null)] | length' 2>/dev/null || echo 0)"
  for i in $(seq 1 450); do   # ≤ 15 min
    task="$(curl -s -m 10 "$ORCH_URL/tasks/$id")" || true
    state="$(printf '%s' "$task" | jq -r '.state // empty')"
    n="$(printf '%s' "$task" | jq -r '[.attempts[] | select(.finished_at != null)] | length')"
    while [ "${shown:-0}" -lt "${n:-0}" ]; do
      printf '%s' "$task" | jq -r --argjson k "$shown" '.attempts[$k] | "  attempt #\(.n)  \(.step)/\(.agent)\(if .work_item != null then "[item \(.work_item)]" else "" end)  \(.state)  gate=\(.gate.name // "-"):\(if .gate.passed then "✔" else "✘" end)\(if (.gate.reasons // []) | length > 0 then " (" + (.gate.reasons | join("; ") | .[0:160]) + ")" else "" end)  \(.summary.seconds // "-")s\(if .retries > 0 then "  retries=\(.retries)" else "" end)"'
      shown=$((shown + 1))
    done
    case "$state" in completed|failed|escalated|cancelled|awaiting_approval) break ;; esac
    sleep 2
  done
  echo
  case "$state" in
    awaiting_approval)
      if [ "$(printf '%s' "$task" | jq -r '.pending.kind // "step"')" = tool ]; then
        printf '%s' "$task" | jq -r '"  ⏸  \(.attempts[.pending.attempt_n - 1].agent) asks to \(.pending.tool.name) \(.pending.tool.args.message // .pending.tool.args.path // "" | tostring | .[0:100] | tojson) (attempt #\(.pending.attempt_n))"'
        printf '%s' "$task" | jq -r '"     wrote so far: \(.pending.writes_so_far | join(", ") | if . == "" then "nothing" else . end)"'
      else
        printf '%s' "$task" | jq -r '"  ⏸  awaiting approval after \(.pending.step) (attempt #\(.pending.attempt_n))\(if .pending.artifact_kind then " — artifact: " + .pending.artifact_kind else "" end)"'
        printf '%s' "$task" | jq -r '(.pending.artifact_kind // "") as $k | if $k != "" then (.artifacts[$k] | tojson | .[0:1200]) else (.attempts[-1].report // "-" | .[0:800]) end' | sed 's/^/     /'
      fi
      echo; echo "  next:  make approve ID=$id   |   make changes ID=$id COMMENT='...'   |   make cancel ID=$id"
      echo "  UI:    $ORCH_URL/" ;;
    completed) ok "task $id completed" ;;
    escalated) printf '%s' "$task" | jq -r '"  ⚠  escalated: \(.escalation.reason)\n     feedback: \(.escalation.feedback // "-" | .[0:400])"'; echo "  next:  make retry ID=$id COMMENT='...'   |   make cancel ID=$id" ;;
    failed) printf '%s' "$task" | jq -r '"  ✘ failed: \(.attempts[-1].error // "-")"' ;;
    cancelled) echo "  cancelled" ;;
    *) die "timed out waiting for task $id (last state: ${state:-unknown})" ;;
  esac
  printf '%s' "$task" | jq -r '"  tokens: \([.attempts[].summary.usage.total // 0] | add)   attempts: \(.attempts|length)   loops: \(.loops)/\(.max_loops)   trace: \(.attempts[-1].trace_url // "-")"'
  [ "$state" = completed ] || [ "$state" = awaiting_approval ]
}
