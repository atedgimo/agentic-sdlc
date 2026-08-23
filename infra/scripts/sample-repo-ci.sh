#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# sample-repo-ci.sh — step 12: give the agents' target repository a CI check, so every draft PR the orchestrator opens
# (branches asdlc/<task-id>) shows pytest green or red before you review it.
#   one commit on TARGET_REPO's main: .github/workflows/tests.yml (pytest on pushes and pull requests, cloud runner, ≈ 1 min)
#   CONFIRM=yes required (outward action); idempotent — an identical workflow file is left alone
# Uses the host's gh login for the push (credential helper), like repo-create.sh.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need gh; need git
: "${TARGET_REPO:=atedgimo/asdlc-sample-calc}"
[ "${CONFIRM:-}" = "yes" ] || die "this commits .github/workflows/tests.yml to https://github.com/$TARGET_REPO — re-run with CONFIRM=yes"
gh auth status >/dev/null 2>&1 || die "gh is not logged in — run: gh auth login"
cred=(-c credential.helper= -c "credential.helper=!gh auth git-credential")
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
log "cloning $TARGET_REPO"
git "${cred[@]}" clone -q --depth 1 "https://github.com/$TARGET_REPO.git" "$tmp"
mkdir -p "$tmp/.github/workflows"
cat > "$tmp/.github/workflows/tests.yml" <<'YML'
# Added by the ASDLC platform (make sample-repo-ci): pytest on every push and pull request, so the draft PRs the
# orchestrator opens on asdlc/<task-id> branches carry a check. Python 3.12, no dependencies beyond pytest.
name: tests
on:
  push:
  pull_request:
jobs:
  pytest:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -q pytest
      - run: PYTHONPATH=. python -m pytest -q
YML
if git -C "$tmp" diff --quiet && [ -z "$(git -C "$tmp" status --porcelain)" ]; then
  ok "$TARGET_REPO already has this workflow"
  exit 0
fi
( cd "$tmp" && git add .github/workflows/tests.yml \
  && git -c user.name=asdlc -c user.email=asdlc@asdlc.local commit -q -m "ci: pytest on pushes and pull requests (added by the ASDLC platform)" ) \
  || die "could not commit"
if ! ( cd "$tmp" && git "${cred[@]}" push -q origin HEAD 2>"$tmp/push.err" ); then
  if grep -q "workflow" "$tmp/push.err"; then
    die "GitHub refuses workflow files from a token without the 'workflow' scope — run once:  gh auth refresh -h github.com -s workflow   (browser prompt), then re-run make sample-repo-ci CONFIRM=yes"
  fi
  die "push failed: $(head -3 "$tmp/push.err")"
fi
ok "workflow committed to $TARGET_REPO main — https://github.com/$TARGET_REPO/actions"
