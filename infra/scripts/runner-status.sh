#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# runner-status.sh — the self-hosted runner: GitHub's view (online/offline/busy) and the service inside the VM.
#   REMOVE=yes CONFIRM=yes   stop, unregister and delete it (make runner-remove)
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need gh; need jq
GITHUB_REPO="${GITHUB_REPO:-$(git -C "$REPO_ROOT" remote get-url origin | sed -E 's#.*github.com[:/]##; s#\.git$##')}"
RUNNER_NAME="${RUNNER_NAME:-asdlc-vm}"

if [ "${REMOVE:-}" = "yes" ]; then
  [ "${CONFIRM:-}" = "yes" ] || die "this unregisters runner '$RUNNER_NAME' from $GITHUB_REPO and deletes it from the VM — re-run with CONFIRM=yes"
  require_vm
  token="$(gh api -X POST "repos/$GITHUB_REPO/actions/runners/remove-token" --jq .token)"
  vm_exec bash -c 'cd "$HOME/actions-runner" 2>/dev/null || exit 0; read -r T; sudo ./svc.sh stop >/dev/null 2>&1 || true; sudo ./svc.sh uninstall >/dev/null 2>&1 || true; ./config.sh remove --token "$T" >/dev/null 2>&1 || true; cd && rm -rf actions-runner; echo "removed from the VM"' <<<"$token"
  ok "runner '$RUNNER_NAME' removed"
  exit 0
fi

log "GitHub: runners of $GITHUB_REPO"
gh api "repos/$GITHUB_REPO/actions/runners" --jq '.runners[] | "  \(.name)  \(.status)\(if .busy then " (busy)" else "" end)  labels: \([.labels[].name] | join(","))"'
if vm_exists && [ "$(vm_state)" = Running ]; then
  log "VM: service"
  vm_exec bash -c 'cd "$HOME/actions-runner" 2>/dev/null && sudo ./svc.sh status 2>/dev/null | grep -E "Active:|actions.runner" | head -2 || echo "  not installed"'
else
  warn "VM '$VM_NAME' is not running — the runner is offline"
fi
echo
echo "  variable ASDLC_EVAL_GATE: $(gh variable get ASDLC_EVAL_GATE --repo "$GITHUB_REPO" 2>/dev/null || echo 'unset (off)')"
