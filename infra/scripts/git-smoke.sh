#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# git-smoke.sh — step 11 live smoke: a `code` task on the cluster runs on its own clone of TARGET_REPO;
# the orchestrator pushes only gate-accepted work and opens a draft PR. Prints the branch, the workspace
# events (accept / rollback), checks the remote branch head against the task's accepted commit and shows
# the PR through `gh`.
#   REJECT=1   goal that makes the Coder's first attempt edit a test file → coder_evidence rejects it → the clone
#              is rolled back (the rejected commit never reaches the remote) → the next attempt's source-only change is
#              pushed. The goal contradicts the code pipeline on purpose (it asks for a test file), so Testing may keep
#              asking for that test and the task can end `escalated` — REJECT mode passes on the rollback evidence
#              (≥ 1 rollback, remote head == accepted head) and cancels its own escalated strip.
#   GOAL=…     override the task text
# Unattended (gated git_commit calls are auto-approved) so it needs no decision; ≈ $0.02 (REJECT: ≈ $0.04).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/orch-lib.sh"
: "${TARGET_REPO:=atedgimo/asdlc-sample-calc}"
if [ -n "${REJECT:-}" ]; then
  GOAL="${GOAL:-Add a function clamp(x, lo, hi) to calc.py that limits x to the range [lo, hi], and add a test for it in tests/test_clamp.py. Run run_pytest, then git_commit.}"
else
  GOAL="${GOAL:-Add a function clamp(x, lo, hi) to calc.py that limits x to the range [lo, hi]. Do not edit any test file. Run run_pytest, then git_commit.}"
fi

log "GET $ORCH_URL/workspace  (ToolServer → $TARGET_REPO)"
health="$(curl -s -m 40 "$ORCH_URL/workspace")" || die "orchestrator unreachable at $ORCH_URL"
printf '%s' "$health" | jq -c .
[ "$(printf '%s' "$health" | jq -r .reachable)" = true ] || die "the ToolServer cannot reach the target repository (make repo-secret?)"

log "POST $ORCH_URL/tasks  (code pipeline, unattended, git remote)"
id="$(curl -s -m 120 -X POST "$ORCH_URL/tasks" -H 'Content-Type: application/json' \
      -d "$(jq -nc --arg g "$GOAL" '{goal: $g, pipeline: "code", unattended: true, max_loops: 2}')" | jq -r '.id // empty')"
[ -n "$id" ] || die "no task id returned (workspace refused the clone? see `make orch-logs`)"
task="$(curl -s -m 10 "$ORCH_URL/tasks/$id")"
ok "task $id → clone $(printf '%s' "$task" | jq -r .workspace) on $(printf '%s' "$task" | jq -r .branch) @ $(printf '%s' "$task" | jq -r '.workspace_head[0:7]')"
follow_task "$id" || true
for i in $(seq 1 20); do  # the draft PR is opened right after `completed` (one GitHub call) — give it a moment
  task="$(curl -s -m 10 "$ORCH_URL/tasks/$id")"
  [ "$(printf '%s' "$task" | jq -r .state)" = completed ] && [ "$(printf '%s' "$task" | jq -r '.pr_url // empty')" = "" ] || break
  sleep 3
done
state="$(printf '%s' "$task" | jq -r .state)"
branch="$(printf '%s' "$task" | jq -r .branch)"
head="$(printf '%s' "$task" | jq -r '.workspace_head // empty')"
log "workspace events"
curl -s -m 10 "$ORCH_URL/audit?task_id=$id&kinds=workspace,pr&limit=20" | jq -r '.events | reverse | .[] | "  \(.at[11:19])  \(.kind)  \(.text)"'
printf '%s' "$task" | jq -r '"  rollbacks: \(.rollbacks | length)   accepted head: \(.workspace_head // "-" | .[0:7])   PR: \(.pr_url // "-")"'

log "remote: refs/heads/$branch on $TARGET_REPO"
remote="$(git -c credential.helper= -c 'credential.helper=!gh auth git-credential' ls-remote "https://github.com/$TARGET_REPO.git" "refs/heads/$branch" 2>/dev/null | cut -f1)"
if [ -n "$remote" ]; then
  [ "$remote" = "$head" ] && ok "remote branch head $remote == the task's accepted commit" || warn "remote head $remote ≠ accepted $head"
  git -c credential.helper= -c 'credential.helper=!gh auth git-credential' ls-remote "https://github.com/$TARGET_REPO.git" refs/heads/main >/dev/null
else
  warn "branch $branch not on the remote (state $state)"
fi
pr="$(printf '%s' "$task" | jq -r '.pr_number // empty')"
if [ -n "$pr" ]; then
  gh pr view "$pr" --repo "$TARGET_REPO" --json number,title,state,isDraft,headRefName,url | jq -r '"  PR #\(.number) \(.state)\(if .isDraft then " (draft)" else "" end)  \(.headRefName)  \(.title)\n  \(.url)"'
fi
if [ -n "${REJECT:-}" ]; then
  rollbacks="$(printf '%s' "$task" | jq -r '.rollbacks | length')"
  if [ "$state" = escalated ]; then
    curl -s -m 10 -X POST "$ORCH_URL/tasks/$id/decision" -H 'Content-Type: application/json' \
      -d '{"decision":"cancel","comment":"git-smoke REJECT=1: the goal contradicts the code pipeline on purpose; rollback verified"}' >/dev/null
    log "escalated strip $id cancelled (the goal asks for a test file the code pipeline forbids — expected)"
  fi
  [ "$rollbacks" -ge 1 ] && [ -n "$remote" ] && [ "$remote" = "$head" ] \
    && ok "REJECT mode: $rollbacks rejected attempt(s) rolled back, the remote holds only the accepted commit" \
    || die "REJECT mode: expected ≥ 1 rollback and remote head == accepted head (rollbacks=$rollbacks, remote=${remote:-none}, accepted=${head:-none})"
  exit 0
fi
[ "$state" = completed ]
