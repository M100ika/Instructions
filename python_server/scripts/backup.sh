#!/usr/bin/env bash
# Read-only snapshot of the selected Compose installation. Never stops services.
set -Eeuo pipefail
umask 077
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[[ $# == 1 ]] || { echo "Usage: scripts/backup.sh NEW_DIRECTORY" >&2; exit 2; }
mkdir -m 700 -- "$1" # Refuse to overwrite any existing backup.
DEST="$(cd "$1" && pwd)"
trap 'echo "Backup incomplete; do not restore it: $DEST" >&2' ERR
# DB first: committed document versions already have immutable files on disk.
docker compose exec -T db pg_dump -U ets -d ets -Fc > "$DEST/database.dump"
docker compose exec -T backend python -c '
import sys, tarfile
from pathlib import Path
from app.config import settings
root = Path(settings().files_dir)
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
    for directory in sorted(root.iterdir()):
        if directory.is_dir() and len(directory.name) == 2:
            archive.add(directory, arcname=directory.name)
' > "$DEST/files.tar"
(cd "$DEST" && sha256sum database.dump files.tar > SHA256SUMS)
printf 'Backup completed: %s\nCheck it with: scripts/restore-check.sh %q\n' "$DEST" "$DEST"
