#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# vertex-probe.sh — prove Vertex works before moving the agents: point the `hello`
# agent at ModelConfig gemini-vertex, run N sequential smoke tests, print latencies,
# then list the project's Vertex quotas. PROBE_N=5 by default. Leaves `hello` on Vertex
# (make apply restores the committed manifest).
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need kubectl; need gcloud
KUBECTL="kubectl --context $KUBE_CONTEXT"
N="${PROBE_N:-5}"
$KUBECTL -n "$NS" get modelconfig gemini-vertex >/dev/null 2>&1 || die "ModelConfig gemini-vertex missing — run 'make vertex-secret'"
log "Pointing agent hello at gemini-vertex"
$KUBECTL -n "$NS" patch agent hello --type merge -p '{"spec":{"declarative":{"modelConfig":"gemini-vertex"}}}' >/dev/null
$KUBECTL -n "$NS" rollout status deploy/hello --timeout=180s >/dev/null
ok_n=0
for i in $(seq 1 "$N"); do
  t0=$(date +%s)
  if AGENT=hello PROMPT="Reply with the single word OK (probe $i)." "$(dirname "$0")/smoke-test.sh" >/tmp/vertex-probe.log 2>&1; then
    ok "probe $i: ok in $(( $(date +%s) - t0 ))s"; ok_n=$((ok_n + 1))
  else
    warn "probe $i: FAILED — $(grep -E 'agent reply|429|error' /tmp/vertex-probe.log | head -2 | tr '\n' ' ' | cut -c1-200)"
  fi
done
log "Vertex quotas for $GCP_PROJECT (aiplatform, generate_content)"
gcloud services quota list --service=aiplatform.googleapis.com --consumer="projects/$GCP_PROJECT" --format='value(metric,unit,quotaBuckets[0].effectiveLimit)' 2>/dev/null | grep -iE 'generate_content|online_prediction' | head -6 || true
[ "$ok_n" -eq "$N" ] && ok "Vertex probe: $ok_n/$N succeeded" || die "Vertex probe: only $ok_n/$N succeeded — check model/region (VERTEX_MODEL, VERTEX_LOCATION) and kagent logs"
