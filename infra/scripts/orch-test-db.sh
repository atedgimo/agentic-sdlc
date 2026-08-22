#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# orch-test-db.sh — run the orchestrator's Postgres repository tests against a
# throwaway Postgres container on the Mac (Docker/OrbStack). Bounded: the
# container is started, waited for (≤ 30 s), used, and removed — always.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need docker; need uv
NAME=asdlc-pg-test; PORT="${TEST_PGPORT:-55432}"
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
log "Starting postgres:18 on 127.0.0.1:$PORT"
docker run -d --name "$NAME" -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test -p "127.0.0.1:$PORT:5432" postgres:18 >/dev/null
for i in $(seq 1 30); do
  docker exec "$NAME" pg_isready -U test -d test >/dev/null 2>&1 && break
  [ "$i" -eq 30 ] && die "postgres did not become ready in 30s"
  sleep 1
done
ok "postgres ready"
cd "$REPO_ROOT/orchestrator"
TEST_PGHOST=127.0.0.1 TEST_PGPORT="$PORT" TEST_PGUSER=test TEST_PGPASSWORD=test TEST_PGDATABASE=test \
  uv run pytest -q tests/test_postgres_repo.py
