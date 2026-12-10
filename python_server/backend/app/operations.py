"""Readiness and offline integrity verification; never contacts external integrations."""

import hashlib
import json
import re
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from .config import settings
from .models import DocumentVersion


@lru_cache
def migration_heads():
    return set(ScriptDirectory(str(Path(__file__).resolve().parents[1] / "migrations")).get_heads())


def check_schema(db):
    if set(db.scalars(text("SELECT version_num FROM alembic_version"))) != migration_heads():
        raise RuntimeError("Database migration required")


def check_storage():
    root = Path(settings().files_dir)
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=root) as probe:
        probe.write(b"ready")
        probe.flush()


def verify_files(db):
    """Verify every immutable version, including archived documents; report no personal data."""
    check_schema(db)
    root = Path(settings().files_dir).resolve()
    checked, failed = 0, 0
    for version in db.scalars(select(DocumentVersion).execution_options(yield_per=100)):
        checked += 1
        key = version.storage_key
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            failed += 1
            continue
        path = root / key[:2] / key
        try:
            if not path.resolve().is_relative_to(root) or path.stat().st_size != version.size:
                failed += 1
                continue
            with path.open("rb") as source:
                actual = hashlib.file_digest(source, "sha256").hexdigest()
            failed += actual != version.sha256
        except OSError:
            failed += 1
    return {"checked": checked, "failed": failed}


def main():
    from .db import SessionLocal

    try:
        with SessionLocal() as db:
            result = verify_files(db)
    except (SQLAlchemyError, OSError, RuntimeError):
        print(json.dumps({"error": "Database or storage verification unavailable"}))
        return 1
    print(json.dumps(result))
    return int(result["failed"] != 0)


if __name__ == "__main__":
    sys.exit(main())
