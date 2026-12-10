"""Synthetic non-empty backup fixture, used only by scripts/check-recovery.sh."""

import hashlib
from pathlib import Path

from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import Direction, Document, DocumentVersion, Task, User
from app.security import passwords

# The isolated rehearsal DB deliberately uses a different password and network.
assert "isolated_restore_only@db:5432/ets" in settings().database_url
with SessionLocal() as db:
    assert not db.scalar(select(User.id).limit(1)), "Fixture requires an empty database"
    direction = Direction(name="Recovery test")
    user = User(
        username="recovery-test",
        full_name="Recovery test",
        role="admin",
        password_hash=passwords.hash("synthetic-recovery-test-only"),
        directions=[direction],
    )
    db.add(user)
    db.flush()
    db.add(Task(title="Recovery sample", direction_id=direction.id, created_by=user.id))
    document = Document(title="Archived sample", category="instruction", created_by=user.id, archived=True)
    db.add(document)
    db.flush()
    for number in (1, 2):
        content = f"Recovery document version {number}\n".encode()
        key = f"{number:032x}"
        path = Path(settings().files_dir) / key[:2] / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        db.add(
            DocumentVersion(
                document_id=document.id,
                number=number,
                filename="sample.txt",
                content_type="text/plain",
                size=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
                storage_key=key,
                uploaded_by=user.id,
            )
        )
    db.commit()
print("Synthetic task and two archived document versions created")
