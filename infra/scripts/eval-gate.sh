#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# eval-gate.sh — the switch for the paid PR evaluation gate (step 12).
#   on      set repository variable ASDLC_EVAL_GATE=on  → .github/workflows/eval-gate.yml runs the regression subset on every PR
#   off     set it to off → the PR job is skipped (the cloud CI still runs); manual runs and the nightly are unaffected
#   status  print it
# Also flippable in GitHub → Settings → Secrets and variables → Actions → Variables.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need gh
GITHUB_REPO="${GITHUB_REPO:-$(git -C "$REPO_ROOT" remote get-url origin | sed -E 's#.*github.com[:/]##; s#\.git$##')}"
case "${1:-status}" in
  on|off)
    gh variable set ASDLC_EVAL_GATE --repo "$GITHUB_REPO" --body "$1"
    ok "ASDLC_EVAL_GATE=$1 on $GITHUB_REPO — PRs $([ "$1" = on ] && echo 'now run the regression eval on the VM runner (≈ $0.05 each)' || echo 'skip the paid eval; the cloud CI still runs')" ;;
  status)
    echo "ASDLC_EVAL_GATE=$(gh variable get ASDLC_EVAL_GATE --repo "$GITHUB_REPO" 2>/dev/null || echo 'unset (off)')" ;;
  *) die "usage: eval-gate.sh on|off|status" ;;
esac
