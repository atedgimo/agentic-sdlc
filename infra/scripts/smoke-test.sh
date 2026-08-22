#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# smoke-test.sh — step-1 exit criterion: one LLM call through kagent.
#
#   AGENT   agent name to invoke          (default: hello)
#   PROMPT  what to ask                   (default: "What is 2+2? …")
#
# Prints: the agent's answer, the controller log tail, and the VM's memory
# headroom (useful when sizing the next steps).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl
command -v kagent >/dev/null 2>&1 || die "kagent CLI missing — run 'make kagent-cli'"
KUBECTL="kubectl --context $KUBE_CONTEXT"
AGENT="${AGENT:-hello}"
PROMPT="${PROMPT:-What is 2+2? Answer in one sentence.}"

$KUBECTL -n "$NS" get secret kagent-gemini >/dev/null 2>&1 \
  || die "Secret 'kagent-gemini' missing — put GOOGLE_API_KEY in .env, then 'make kagent-install'"
$KUBECTL -n "$NS" get agent "$AGENT" >/dev/null 2>&1 \
  || die "Agent '$AGENT' not found — run 'make apply'"

log "Agent status"
$KUBECTL -n "$NS" get modelconfig,agent

# kagent runs each Declarative Agent as its own Deployment; give it ≤ 3 min to pull/start.
if $KUBECTL -n "$NS" get deploy "$AGENT" >/dev/null 2>&1; then
  log "Waiting for agent Deployment '$AGENT' (≤ 3 min)"
  $KUBECTL -n "$NS" rollout status deploy/"$AGENT" --timeout=180s
fi

# The CLI talks to the controller at localhost:8083; open a port-forward if nothing is listening.
PF_PID=""
if ! (exec 3<>/dev/tcp/127.0.0.1/8083) 2>/dev/null; then
  log "Port-forwarding kagent-controller → localhost:8083 (temporary)"
  $KUBECTL -n "$NS" port-forward service/kagent-controller 8083:8083 >/dev/null 2>&1 &
  PF_PID=$!
  trap '[ -n "$PF_PID" ] && kill "$PF_PID" 2>/dev/null' EXIT
  for i in 1 2 3 4 5 6 7 8 9 10; do (exec 3<>/dev/tcp/127.0.0.1/8083) 2>/dev/null && break; sleep 1; done
fi

log "Invoking '$AGENT': $PROMPT"
kubectl config use-context "$KUBE_CONTEXT" >/dev/null
# The CLI prints the A2A task as JSON and exits 0 even when the task failed — judge by status.state.
out="$(kagent invoke --agent "$AGENT" --namespace "$NS" --task "$PROMPT" --timeout "${INVOKE_TIMEOUT:-2m}" 2>&1)" || true
state="$(printf '%s' "$out" | jq -r '.status.state // empty' 2>/dev/null || true)"
reply="$(printf '%s' "$out" | jq -r '[.. | objects | select(.role? == "agent") | .parts[]? | .text?] | map(select(. != null)) | last // empty' 2>/dev/null || true)"

echo
echo "  task state : ${state:-unknown}"
echo "  agent reply: ${reply:-<none>}"
echo

log "VM memory headroom"
vm_exec free -h

if [ "$state" = "completed" ] && [ -n "$reply" ]; then
  ok "smoke test PASSED — agent '$AGENT' completed the task"
else
  warn "raw CLI output:"; printf '%s\n' "$out" | head -c 2000; echo
  warn "recent controller errors:"
  $KUBECTL -n "$NS" logs deploy/kagent-controller --tail=200 2>/dev/null | grep '"level":"error"' | tail -3 | cut -c1-300 || true
  die "smoke test FAILED (task state: ${state:-unknown})"
fi
