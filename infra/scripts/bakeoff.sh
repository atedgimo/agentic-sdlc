#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# bakeoff.sh — step 15: run the coder dataset through each Coder harness N times and write one report per run.
#
#   ARMS="baseline goose mini"   which arms to run (default: all three)
#   REPEATS=3                    runs per arm — 8 items once cannot separate a real difference from model flake
#   CONCURRENCY=2                the SAME for every arm (it is part of "everything else held constant")
#   PREFIX=s15                   run names become <prefix>-<arm>-<n>
#
# Each arm is selected by ONE env var on the staging orchestrator (CODER_A2A_URL); nothing else changes — same dataset,
# same gates, same evaluators, same thresholds, same model. RETRIES=0 on purpose: a retry would hide the variance we
# are here to measure.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need jq
ARMS="${ARMS:-baseline goose mini}"
REPEATS="${REPEATS:-3}"
CONCURRENCY="${CONCURRENCY:-2}"
PREFIX="${PREFIX:-s15}"
NS_ENV="${NS_ENV:-asdlc-staging}"
KUBECTL="kubectl --context $KUBE_CONTEXT -n $NS_ENV"

select_arm() {  # select_arm baseline|goose|mini — one env var, then wait for the new pod
  local arm="$1" url=""
  case "$arm" in
    baseline) url="" ;;
    goose|mini) url="http://harness.$NS_ENV.svc.cluster.local:8080/a2a/$arm/" ;;
    *) die "unknown arm '$arm' (baseline|goose|mini)" ;;
  esac
  if [ -z "$url" ]; then
    $KUBECTL set env deploy/orchestrator CODER_A2A_URL- >/dev/null
  else
    $KUBECTL set env deploy/orchestrator "CODER_A2A_URL=$url" >/dev/null
  fi
  $KUBECTL rollout status deploy/orchestrator --timeout=180s >/dev/null
  local seen
  seen="$($KUBECTL get deploy orchestrator -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="CODER_A2A_URL")].value}')"
  ok "arm $arm → CODER_A2A_URL='${seen:-<unset: the kagent Coder>}'"
}

for arm in $ARMS; do
  log "=== arm: $arm"
  select_arm "$arm"
  for i in $(seq 1 "$REPEATS"); do
    run="$PREFIX-$arm-$i"
    log "run $run ($i/$REPEATS)"
    ( cd "$REPO_ROOT" && make eval-run FAMILY=coder RUN="$run" CONCURRENCY="$CONCURRENCY" RETRIES=0 ) || warn "$run finished non-zero (thresholds are informational here; the report is the record)"
  done
done

log "restoring the baseline Coder"
select_arm baseline
ok "bake-off done — reports in experiments/runs/$PREFIX-*.md ; compare with: make bakeoff-report PREFIX=$PREFIX"
