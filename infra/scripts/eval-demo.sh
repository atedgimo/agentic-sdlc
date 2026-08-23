#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# eval-demo.sh — the evaluation harness end to end, for free: start the orchestrator's demo backend on a
# spare port, run every dataset family through it with the fake judge, write the report, stop the backend.
#   FAMILY=all|pdm|…   LIMIT=<n per family>   RUN=<name>
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
PORT="${EVAL_DEMO_PORT:-8089}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
log "starting the demo backend on :$PORT"
( cd "$ROOT/orchestrator" && DEMO_DELAY=0 DEMO_TESTING_FAIL_FIRST=0 PORT="$PORT" HOST=127.0.0.1 uv run python -m asdlc_orchestrator.demo >"${TMPDIR:-/tmp}/asdlc-eval-demo.log" 2>&1 ) &
pid=$!
trap 'kill $pid 2>/dev/null || true' EXIT
for i in $(seq 1 40); do curl -s -m 2 "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1 && break; sleep 0.5; done
curl -s -m 2 "http://127.0.0.1:$PORT/healthz" >/dev/null || die "demo backend did not start (see ${TMPDIR:-/tmp}/asdlc-eval-demo.log)"
ok "demo backend up"
cd "$ROOT/experiments"
PYTHONUNBUFFERED=1 uv run python -m eval.run --target demo --judge fake --orchestrator "http://127.0.0.1:$PORT" \
  --family "${FAMILY:-all}" ${LIMIT:+--limit "$LIMIT"} ${RUN:+--run "$RUN"}
