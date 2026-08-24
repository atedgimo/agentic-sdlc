#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# ci-smoke.sh — unpaid post-deploy checks (step 12): the orchestrator answers and knows its workspace, the ToolServer
# reaches the target repository with its token, every agent is Ready, the board serves its page. No model call.
#   ORCH_URL (default http://$VM_IP:30084) · BOARD_URL (default http://$VM_IP:30086)
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need curl; need jq; need kubectl
KUBECTL="kubectl --context $KUBE_CONTEXT"
VM_IP="${VM_IP:-$(vm_ip 2>/dev/null || echo 127.0.0.1)}"
ORCH_URL="${ORCH_URL:-http://$VM_IP:30084}"
BOARD_URL="${BOARD_URL:-http://$VM_IP:30086}"
ORCH_NS="${ORCH_NS:-asdlc}"
AGENTS_NS="${AGENTS_NS:-$ORCH_NS}"   # step 13: each environment's agents live in its own namespace
fail=0
check() { if "$@" >/dev/null 2>&1; then ok "$name"; else warn "$name — FAILED"; fail=1; fi; }

name="orchestrator /healthz"; check sh -c "curl -s -m 10 '$ORCH_URL/healthz' | jq -e '.status == \"ok\"'"
name="orchestrator knows its image";  echo "    $($KUBECTL -n "$ORCH_NS" get deploy orchestrator -o jsonpath='{.spec.template.spec.containers[0].image}')"
# right after a deploy the ToolServer pod is still rolling for a few seconds — give the probe a bounded number of tries
name="workspace API reachable, token mounted"; check sh -c "for i in 1 2 3 4 5 6 7 8; do curl -s -m 60 '$ORCH_URL/workspace' | jq -e '.reachable == true and .token == true' >/dev/null 2>&1 && exit 0; sleep 10; done; exit 1"
for a in coder testing pdm architect techlead; do
  name="agent $a Ready ($AGENTS_NS)"; check sh -c "$KUBECTL -n '$AGENTS_NS' get agent '$a' -o jsonpath='{.status.conditions[?(@.type==\"Ready\")].status}' | grep -q True"
done
name="board answers"; check sh -c "[ \"\$(curl -s -m 10 -o /dev/null -w '%{http_code}' '$BOARD_URL/')\" = 200 ]"
name="board proxies /api"; check sh -c "curl -s -m 10 '$BOARD_URL/api/healthz' | jq -e '.status == \"ok\"'"
[ "$fail" = 0 ] && ok "smoke green" || die "smoke failed"
