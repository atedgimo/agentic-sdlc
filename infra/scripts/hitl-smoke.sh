#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# hitl-smoke.sh — step 8 live smoke: a `code` task runs the real Coder, which pauses before git_commit
# (kagent requireApproval → the orchestrator hands the call to the reviewer). Then:
#   RESTART=1            restart the orchestrator Deployment while paused (the pause must survive)
#   RESTART=coder        restart the Coder agent pod while paused (kagent's session must survive)
#   RESTART=both         both
#   DECISION=approve     (default) allow the commit → the run resumes → Testing → completed
#   DECISION=changes     reject it with COMMENT='…' → the Coder adapts and ends without a commit
#   DECISION=cancel      end the task
# Prints the pending ask, the decision, the run's end and the workspace's last commit.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/orch-lib.sh"
DECISION="${DECISION:-approve}"
GOAL="${GOAL:-Add a function clamp(x, lo, hi) to calc.py that limits x to the range [lo, hi]. Do not edit any test file. Run run_pytest, then git_commit.}"

log "POST $ORCH_URL/tasks  (code pipeline, Coder gated on git_commit)"
id="$(curl -s -m 15 -X POST "$ORCH_URL/tasks" -H 'Content-Type: application/json' \
      -d "$(jq -nc --arg g "$GOAL" '{goal: $g, pipeline: "code"}')" | jq -r .id)"
[ -n "$id" ] && [ "$id" != null ] || die "no task id returned"
ok "task $id"
follow_task "$id" || true
task="$(curl -s -m 10 "$ORCH_URL/tasks/$id")"
kind="$(printf '%s' "$task" | jq -r '.pending.kind // empty')"
[ "$kind" = tool ] || die "expected a tool pause, got state $(printf '%s' "$task" | jq -r .state) (pending kind: ${kind:-none})"
ok "paused on $(printf '%s' "$task" | jq -r '.pending.tool.name') — a2a task $(printf '%s' "$task" | jq -r '.pending.a2a_task_id')"

case "${RESTART:-0}" in
  1|both)
    log "restarting the orchestrator while paused"
    kubectl --context "${KUBE_CONTEXT:-asdlc}" -n "${ORCH_NS:-asdlc}" rollout restart deploy/orchestrator >/dev/null
    kubectl --context "${KUBE_CONTEXT:-asdlc}" -n "${ORCH_NS:-asdlc}" rollout status deploy/orchestrator --timeout=180s | tail -1
    for i in $(seq 1 30); do curl -s -m 3 "$ORCH_URL/healthz" >/dev/null 2>&1 && break; sleep 2; done
    state="$(curl -s -m 10 "$ORCH_URL/tasks/$id" | jq -r '"\(.state) / pending \(.pending.kind // "none")"')"
    [ "$state" = "awaiting_approval / pending tool" ] || die "pause did not survive the restart: $state"
    ok "pause survived the orchestrator restart ($state)" ;;
esac
case "${RESTART:-0}" in
  coder|both)
    log "restarting the Coder agent pod while paused (the A2A task + ADK session live in the kagent controller)"
    kubectl --context "${KUBE_CONTEXT:-asdlc}" -n "${NS:-kagent}" rollout restart deploy/coder >/dev/null
    kubectl --context "${KUBE_CONTEXT:-asdlc}" -n "${NS:-kagent}" rollout status deploy/coder --timeout=180s | tail -1
    ok "Coder pod restarted" ;;
esac

log "decision: $DECISION ${COMMENT:+— $COMMENT}"
ID="$id" DECISION="$DECISION" COMMENT="${COMMENT:-}" "$(dirname "$0")/orch-decide.sh" || true
task="$(curl -s -m 10 "$ORCH_URL/tasks/$id")"
printf '%s' "$task" | jq -r '"  state: \(.state)   approvals: \([.attempts[].approvals[]? | "\(.tool):\(.decision)\(if .auto then "(auto)" else "" end)"] | join(", "))   commits: \([.attempts[].summary.commits[]?] | join(", "))"'
log "workspace: last commit"
kubectl --context "${KUBE_CONTEXT:-asdlc}" -n "${NS:-kagent}" exec deploy/toolserver -- sh -c 'cd /workspace/sample-project && git log --oneline -1' 2>/dev/null || true
