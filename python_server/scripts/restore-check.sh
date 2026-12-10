#!/usr/bin/env bash
# Restores ONLY into a disposable, uniquely named Compose project, never production.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ $# == 1 ]] || { echo "Usage: scripts/restore-check.sh BACKUP_DIRECTORY" >&2; exit 2; }
SOURCE="$(cd "$1" && pwd)"
# Require exactly our two archive names, not arbitrary paths from a supplied manifest.
python3 - "$SOURCE" <<'PY'
import hashlib, pathlib, sys
root = pathlib.Path(sys.argv[1])
expected = []
for name in ('database.dump', 'files.tar'):
    with (root / name).open('rb') as source:
        digest = hashlib.sha256()
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    expected.append(f'{digest.hexdigest()}  {name}\n')
if (root / 'SHA256SUMS').read_text() != ''.join(expected):
    sys.exit('Backup checksums do not match; restore refused')
PY
TOKEN="$(mktemp -d /tmp/ets-restore-XXXXXXXX)"
PROJECT="$(basename "$TOKEN" | tr '[:upper:]' '[:lower:]')"
compose() { docker compose --env-file /dev/null -p "$PROJECT" -f "$ROOT/infra/compose.restore.yml" "$@"; }
cleanup() {
  local result=$?
  compose down -v >/dev/null 2>&1 || true
  rmdir "$TOKEN"
  return "$result"
}
trap cleanup EXIT
compose up -d --wait db
compose exec -T db pg_restore --exit-on-error --no-owner --no-privileges -U ets -d ets < "$SOURCE/database.dump"
compose run --rm -T --no-deps verifier python -c '
import sys, tarfile
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
    archive.extractall("/data/files", filter="data")
' < "$SOURCE/files.tar"
compose run --rm -T --no-deps verifier
printf 'Recovery rehearsal passed; disposable database and files will be removed.\n'
