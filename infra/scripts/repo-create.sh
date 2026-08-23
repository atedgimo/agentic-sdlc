#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# repo-create.sh — step 11: create the agents' TARGET repository on GitHub and
# push the sample calculator as its `main`.
#
# The agents never touch this monorepo: every task clones TARGET_REPO into the
# ToolServer's PVC, works on branch asdlc/<task-id>, and the orchestrator pushes
# only gate-accepted work and opens a draft PR. The repo is private.
#
#   TARGET_REPO  owner/name (from .env; default atedgimo/asdlc-sample-calc)
#   CONFIRM=yes  required — creating a repository is an outward action
#
# Idempotent: an existing repository is kept; `main` is seeded only when empty.
# Uses the host's `gh` login for both the API call and the push (credential helper).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need gh; need git; need jq
: "${TARGET_REPO:=atedgimo/asdlc-sample-calc}"
SEED_DIR="$REPO_ROOT/toolserver/seed/sample-project"
[ -d "$SEED_DIR" ] || die "seed project missing: $SEED_DIR"
[ "${CONFIRM:-}" = "yes" ] || die "this creates https://github.com/$TARGET_REPO (private) — re-run with CONFIRM=yes"
gh auth status >/dev/null 2>&1 || die "gh is not logged in — run: gh auth login"

if gh repo view "$TARGET_REPO" --json name >/dev/null 2>&1; then
  ok "repository $TARGET_REPO already exists"
else
  log "Creating private repository $TARGET_REPO"
  gh repo create "$TARGET_REPO" --private \
    --description "ASDLC sample project — the agents' target repository (branches asdlc/<task-id>, draft PRs from the orchestrator)" >/dev/null
  ok "created https://github.com/$TARGET_REPO"
fi

url="https://github.com/$TARGET_REPO.git"
cred=(-c credential.helper= -c "credential.helper=!gh auth git-credential")
if git "${cred[@]}" ls-remote --heads "$url" main 2>/dev/null | grep -q refs/heads/main; then
  ok "main already has commits — seed skipped"
else
  tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
  cp -R "$SEED_DIR/." "$tmp/"
  ( cd "$tmp" \
    && git init -q -b main \
    && git add -A \
    && git -c user.name=asdlc-seed -c user.email=seed@asdlc.local commit -q -m "seed: sample calculator with 2 failing tests" \
    && git remote add origin "$url" \
    && git "${cred[@]}" push -q -u origin main )
  ok "seeded main with the sample calculator ($(ls "$SEED_DIR" | tr '\n' ' '))"
fi
echo
echo "Next: a fine-grained personal access token for $TARGET_REPO (Contents: read/write, Pull requests: read/write, Metadata: read)"
echo "      https://github.com/settings/personal-access-tokens/new  →  .env: GITHUB_TARGET_TOKEN=…  →  make repo-secret"
