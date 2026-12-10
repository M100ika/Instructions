#!/usr/bin/env bash
# End-to-end backup/restore test with synthetic data. No production services or secrets.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ETS_VERIFY_IMAGE="${ETS_VERIFY_IMAGE:-ets-recovery-check:local}"
WORK="$(mktemp -d /tmp/ets-recovery-test-XXXXXXXX)"
PROJECT="$(basename "$WORK" | tr '[:upper:]' '[:lower:]')"
sed 's/^  verifier:/  backend:/' "$ROOT/infra/compose.restore.yml" > "$WORK/source.yml"
cat > "$WORK/override.yml" <<'YAML'
services:
  backend:
    command: ["sleep", "infinity"]
YAML
export COMPOSE_FILE="$WORK/source.yml:$WORK/override.yml" COMPOSE_PROJECT_NAME="$PROJECT"
compose() { docker compose --env-file /dev/null "$@"; }
cleanup() {
  local result=$?
  compose down -v >/dev/null 2>&1 || true
  rm -rf "$WORK"
  return "$result"
}
trap cleanup EXIT
docker build -q -t "$ETS_VERIFY_IMAGE" "$ROOT/backend"
compose up -d --wait db backend
compose exec -T backend alembic upgrade head
compose exec -T backend python < "$ROOT/backend/tests/seed_recovery.py"
compose exec -T backend python -m app.operations
# backup.sh uses this script's explicit Compose project/files, never the default installation.
"$ROOT/scripts/backup.sh" "$WORK/backup"
"$ROOT/scripts/restore-check.sh" "$WORK/backup"
# Checksum corruption must be rejected before containers are created.
printf 'corrupt' >> "$WORK/backup/files.tar"
if "$ROOT/scripts/restore-check.sh" "$WORK/backup"; then
  echo "ERROR: corrupt backup was accepted" >&2; exit 1
fi
printf 'Backup, isolated recovery and corruption rejection passed.\n'
