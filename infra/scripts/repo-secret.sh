#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# repo-secret.sh — step 11: the ToolServer's GitHub credential.
#
# Secret kagent/asdlc-target-repo  { token, repo }  from the git-ignored .env:
#   GITHUB_TARGET_TOKEN  a fine-grained PAT scoped to TARGET_REPO only
#                        (Contents: read/write, Pull requests: read/write, Metadata: read)
#   TARGET_REPO          owner/name (default atedgimo/asdlc-sample-calc)
# The MCPServer patch mounts it at /etc/asdlc/github (token + repo files); git
# gets the token per command as an HTTP header — it is never written to disk
# inside a clone and never printed here.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl
KUBECTL="kubectl --context $KUBE_CONTEXT"
: "${TARGET_REPO:=atedgimo/asdlc-sample-calc}"
[ -n "${GITHUB_TARGET_TOKEN:-}" ] || die "GITHUB_TARGET_TOKEN missing in .env — create a fine-grained PAT for $TARGET_REPO at https://github.com/settings/personal-access-tokens/new (Contents rw, Pull requests rw, Metadata r)"
case "$TARGET_REPO" in */*) ;; *) die "TARGET_REPO must be owner/name (got '$TARGET_REPO')";; esac

$KUBECTL -n "$NS" create secret generic asdlc-target-repo \
  --from-literal=token="$GITHUB_TARGET_TOKEN" \
  --from-literal=repo="$TARGET_REPO" \
  --dry-run=client -o yaml | $KUBECTL apply -f - >/dev/null
ok "Secret $NS/asdlc-target-repo (token + repo $TARGET_REPO) up to date"
