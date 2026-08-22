#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# orch-task.sh — submit one task to the orchestrator and follow it to the end.
#
#   GOAL      what to achieve (default: the sample-project task)
#   PROJECT   workspace directory (default sample-project)
#   AGENT     agent name from the declared pipeline (default coder)
#   ORCH_URL  default http://<vm-ip>:30084
#
# POST /tasks → poll GET /tasks/{id} every 2 s, at most 5 minutes (bounded),
# then print state, summary, report and the Langfuse trace URL.
# Exit code: 0 completed, 1 failed, 2 timeout/unreachable.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need curl; need jq
ORCH_URL="${ORCH_URL:-http://$(vm_ip):30084}"
GOAL="${GOAL:-make all tests in tests/test_calc.py pass by editing calc.py only (do not touch the tests). Run the tests after each change. When they pass, commit with a clear message and report what you changed.}"
PROJECT="${PROJECT:-sample-project}"
AGENT="${AGENT:-coder}"

log "POST $ORCH_URL/tasks  (agent=$AGENT project=$PROJECT)"
resp="$(jq -nc --arg g "$GOAL" --arg p "$PROJECT" --arg a "$AGENT" '{goal:$g, project:$p, agent:$a}' \
  | curl -s -m 15 -X POST "$ORCH_URL/tasks" -H 'Content-Type: application/json' -d @-)" || die "orchestrator unreachable at $ORCH_URL"
id="$(printf '%s' "$resp" | jq -r '.id // empty')"
[ -n "$id" ] || die "unexpected response: $resp"
ok "task $id accepted"

state=""
for i in $(seq 1 150); do
  task="$(curl -s -m 10 "$ORCH_URL/tasks/$id")" || true
  state="$(printf '%s' "$task" | jq -r '.state // empty')"
  case "$state" in completed|failed) break ;; esac
  [ $((i % 5)) -eq 0 ] && printf '  … %s (%ss)\n' "${state:-?}" $((i * 2))
  sleep 2
done
case "$state" in
  completed|failed) ;;
  *) die "timed out after 5 min (last state: ${state:-unknown}) — check: make orch-logs" ;;
esac

echo
printf '%s' "$task" | jq -r '
  "  state      : \(.state)",
  "  attempt    : #\(.attempts[-1].n) agent=\(.attempts[-1].agent) a2a=\(.attempts[-1].a2a_state // "-") seconds=\(.attempts[-1].summary.seconds // "-")",
  "  summary    : llm_turns=\(.attempts[-1].summary.llm_turns // "-") tool_calls=\(.attempts[-1].summary.tool_calls // "-") tokens=\(.attempts[-1].summary.usage.total // "-")",
  "  error      : \(.attempts[-1].error // "-")",
  "  trace      : \(.attempts[-1].trace_url // "-")",
  "  report     :", (.attempts[-1].report // "-" | split("\n") | map("    " + .) | join("\n"))'
[ "$state" = completed ] && ok "task $id completed" || die "task $id failed"
