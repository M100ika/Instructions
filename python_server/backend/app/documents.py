"""Documents with immutable versions.

Files live under settings().files_dir (a volume outside the web root) with random keys; the
original name is metadata only. Uploads are streamed with a size limit, checked by extension
and file signature, written to a temporary file and moved into place atomically before the
database row is committed. Downloads go through an authorized route as attachments.
"""

import hashlib
import os
import secrets
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from . import service
from .config import settings
from .db import SessionLocal
from .models import Asset, AuditEvent, Direction, Document, DocumentVersion, User

ZIP = b"PK\x03\x04"
TYPES = {
    "pdf": ("application/pdf", lambda head: head.startswith(b"%PDF-")),
    "png": ("image/png", lambda head: head.startswith(b"\x89PNG\r\n\x1a\n")),
    "jpg": ("image/jpeg", lambda head: head.startswith(b"\xff\xd8\xff")),
    "jpeg": ("image/jpeg", lambda head: head.startswith(b"\xff\xd8\xff")),
    "webp": ("image/webp", lambda head: head[:4] == b"RIFF" and head[8:12] == b"WEBP"),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        lambda head: head.startswith(ZIP),
    ),
    "xlsx": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        lambda head: head.startswith(ZIP),
    ),
    "txt": ("text/plain; charset=utf-8", lambda head: b"\x00" not in head),
}
CATEGORIES = {"schematic", "instruction", "regulation", "error_codes", "photo", "other"}


def root():
    return Path(settings().files_dir)


def clean_name(raw):
    name = unquote(raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*').strip(" .")[:200]
    if not name:
        raise HTTPException(422, "Укажите имя файла")
    return name


async def receive(request, filename):
    """Stream the body into a temporary file inside the storage volume (same filesystem)."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in TYPES:
        raise HTTPException(415, "Допустимы PDF, PNG, JPEG, WEBP, TXT, DOCX и XLSX")
    content_type, signature = TYPES[extension]
    limit = settings().files_max_mb * 1024 * 1024
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(413, f"Файл больше {settings().files_max_mb} МБ")
    staging = root() / "tmp"
    staging.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=staging)
    digest, size, head = hashlib.sha256(), 0, b""
    try:
        with os.fdopen(handle, "wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"Файл больше {settings().files_max_mb} МБ")
                if len(head) < 4096:
                    head += chunk[: 4096 - len(head)]
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise HTTPException(422, "Файл пустой")
        if not signature(head):
            raise HTTPException(415, "Содержимое файла не соответствует его типу")
        if extension == "txt":
            try:
                Path(temporary).read_text(encoding="utf-8")
            except UnicodeDecodeError:
                raise HTTPException(415, "Текстовый файл должен быть в кодировке UTF-8") from None
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return {"path": temporary, "size": size, "sha256": digest.hexdigest(), "content_type": content_type}


def effective_direction(db, document):
    if document.direction_id:
        return document.direction_id
    asset = db.get(Asset, document.asset_id) if document.asset_id else None
    return asset.direction_id if asset else None


def can_manage(user, direction_id):
    if user.role == "admin":
        return True
    return user.role == "senior" and direction_id is not None and direction_id in service.directions(user)


def listing(user):
    """Documents with their effective direction (own, or of the asset); None is visible to all."""
    asset = aliased(Asset)
    direction = func.coalesce(Document.direction_id, asset.direction_id)
    query = select(Document, direction.label("scope")).outerjoin(asset, asset.id == Document.asset_id)
    if user.role not in {"admin", "senior"}:
        query = query.where(or_(direction.is_(None), direction.in_(service.directions(user))))
    return query, asset


def get(db, user, document_id, lock=False):
    query, _ = listing(user)
    row = db.execute(query.where(Document.id == document_id)).first()
    if not row:
        raise HTTPException(404, "Документ не найден")
    if lock:
        db.scalar(select(Document).where(Document.id == document_id).with_for_update())
    return row[0], row[1]


def place(upload):
    """Move the verified temporary file under a random key; the caller commits or removes it."""
    key = secrets.token_hex(16)
    final = root() / key[:2] / key
    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(upload["path"], final)
    return key, final


def store(user_id, upload, filename, note, document_id=None, meta=None):
    """Runs in a worker thread with its own session. Exactly one of document_id/meta is given."""
    final = None
    try:
        with SessionLocal() as db:
            user = db.get(User, user_id)
            if document_id is None:
                if meta["asset_id"] is not None and meta["direction_id"] is not None:
                    raise HTTPException(422, "Укажите объект или направление, но не оба")
                if meta["asset_id"] is not None and not db.get(Asset, meta["asset_id"]):
                    raise HTTPException(422, "Объект не найден")
                if meta["direction_id"] is not None and not db.get(Direction, meta["direction_id"]):
                    raise HTTPException(422, "Направление не найдено")
                document = Document(created_by=user.id, **meta)
                scope = effective_direction(db, document)
                if not can_manage(user, scope):
                    raise HTTPException(403, "Документы направления добавляет его старший или администратор")
                db.add(document)
                db.flush()
                number = 1
            else:
                document, scope = get(db, user, document_id, lock=True)
                if not can_manage(user, scope):
                    raise HTTPException(403, "Документы направления добавляет его старший или администратор")
                if document.archived:
                    raise HTTPException(409, "Документ в архиве")
                number = (
                    db.scalar(
                        select(func.max(DocumentVersion.number)).where(
                            DocumentVersion.document_id == document.id
                        )
                    )
                    or 0
                ) + 1
            key, final = place(upload)
            version = DocumentVersion(
                document_id=document.id,
                number=number,
                filename=filename,
                content_type=upload["content_type"],
                size=upload["size"],
                sha256=upload["sha256"],
                storage_key=key,
                note=note,
                uploaded_by=user.id,
            )
            db.add(version)
            db.flush()
            db.add(
                AuditEvent(
                    actor_id=user.id,
                    action="document_uploaded",
                    entity_id=str(document.id),
                    details={"version": number, "sha256": upload["sha256"], "size": upload["size"]},
                )
            )
            db.commit()
            return document.id
    except BaseException:
        # Nothing is left behind when validation or the commit fails.
        Path(upload["path"]).unlink(missing_ok=True)
        if final is not None:
            final.unlink(missing_ok=True)
        raise


def version_json(version):
    return {
        "id": version.id,
        "number": version.number,
        "filename": version.filename,
        "content_type": version.content_type,
        "size": version.size,
        "sha256": version.sha256,
        "note": version.note,
        "uploaded_by": version.uploaded_by,
        "uploaded_at": version.uploaded_at,
    }


def document_json(document, scope, user, latest=None):
    return {
        "id": document.id,
        "title": document.title,
        "category": document.category,
        "asset_id": document.asset_id,
        "direction_id": document.direction_id,
        "scope_direction_id": scope,
        "archived": document.archived,
        "created_at": document.created_at,
        "can_manage": can_manage(user, scope),
        "latest": version_json(latest) if latest else None,
    }


def file_path(version):
    return root() / version.storage_key[:2] / version.storage_key
