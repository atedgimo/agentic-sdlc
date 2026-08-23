#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# secret-guard.sh — refuse to commit or merge credentials (step 12; the grep we ran by hand before every commit).
#
#   infra/scripts/secret-guard.sh            scan every tracked file          (make guard; the CI `guard` job)
#   infra/scripts/secret-guard.sh --staged   scan only the lines being added  (a pre-commit hook, if you want one)
#
# Key shapes used around this project: Langfuse pk-lf-/sk-lf-, Google API keys (AIza…), OpenRouter sk-or-v1-…, GitHub
# tokens (ghp_…, github_pat_…), JSON service-account keys and PEM private keys. Exit 1 with the offending lines (values
# are cut after a few characters) — never prints a whole secret.
# -----------------------------------------------------------------------------
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
PATTERN='pk-lf-[A-Za-z0-9-]{8,}|sk-lf-[A-Za-z0-9-]{8,}|AIza[0-9A-Za-z_-]{20,}|sk-or-v1-[0-9a-f]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"private[_]key"|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY'
# this file names the patterns it looks for; everything else is fair game
EXCLUDE='^infra/scripts/secret-guard\.sh:'

if [ "${1:-}" = "--staged" ]; then
  hits="$(git diff --cached -U0 --no-color | grep -E '^\+[^+]' | grep -E "$PATTERN" || true)"
else
  hits="$(git ls-files -z | xargs -0 grep -nE -- "$PATTERN" 2>/dev/null | grep -vE "$EXCLUDE" || true)"
fi

if [ -n "$hits" ]; then
  echo "✘ secret-looking content found:" >&2
  # show the file:line and the first 24 characters of the match, not the value
  printf '%s\n' "$hits" | sed -E 's/((pk-lf-|sk-lf-|AIza|sk-or-v1-|ghp_|github_pat_)[A-Za-z0-9_-]{4})[A-Za-z0-9_-]*/\1…/g' | cut -c1-160 >&2
  exit 1
fi
echo "✔ no secret patterns in $([ "${1:-}" = "--staged" ] && echo "the staged changes" || echo "$(git ls-files | wc -l | tr -d ' ') tracked files")"
