"""Asset registry: premises, labs, systems and equipment with a parent hierarchy.

Everyone sees assets of their directions (seniors and administrators see all); the direction's
senior or an administrator maintains them. Assets are decommissioned, never deleted: their
history of tasks and documents stays.
"""

from fastapi import HTTPException
from sqlalchemy import or_, select

from . import service
from .models import Asset, AuditEvent, User

KINDS = {"location": "Помещение", "lab": "Лаборатория", "system": "Система", "equipment": "Оборудование"}
FIELDS = [
    "name",
    "kind",
    "parent_id",
    "direction_id",
    "inventory_number",
    "location",
    "responsible_id",
    "description",
]


def visible(user):
    if user.role in {"admin", "senior"}:
        return True
    return or_(Asset.direction_id.is_(None), Asset.direction_id.in_(service.directions(user)))


def get(db, user, asset_id, lock=False):
    query = select(Asset).where(Asset.id == asset_id, visible(user))
    asset = db.scalar(query.with_for_update() if lock else query)
    if not asset:
        raise HTTPException(404, "Объект не найден")
    return asset


def can_manage(user, direction_id):
    if user.role == "admin":
        return True
    return user.role == "senior" and direction_id is not None and direction_id in service.directions(user)


def require_manage(user, direction_id):
    if not can_manage(user, direction_id):
        raise HTTPException(403, "Объектами направления управляет его старший или администратор")


def validate(db, user, asset, data):
    if data.direction_id:
        service.direction(db, data.direction_id)
    require_manage(user, data.direction_id)
    if data.parent_id is not None:
        parent = db.get(Asset, data.parent_id)
        if not parent:
            raise HTTPException(422, "Родительский объект не найден")
        # Walk up from the new parent: the asset must not become its own ancestor.
        cursor = parent
        while cursor is not None:
            if asset.id is not None and cursor.id == asset.id:
                raise HTTPException(422, "Объект не может входить сам в себя")
            cursor = db.get(Asset, cursor.parent_id) if cursor.parent_id else None
    if data.responsible_id:
        responsible = db.get(User, data.responsible_id)
        if not responsible or not responsible.active:
            raise HTTPException(422, "Ответственный должен быть активным сотрудником")
        if data.direction_id and data.direction_id not in service.directions(responsible):
            raise HTTPException(422, "Ответственный должен состоять в направлении объекта")
    if data.inventory_number:
        duplicate = select(Asset.id).where(Asset.inventory_number == data.inventory_number)
        if asset.id is not None:
            duplicate = duplicate.where(Asset.id != asset.id)
        if db.scalar(duplicate):
            raise HTTPException(409, "Объект с таким инвентарным номером уже есть")


def save(db, user, asset, data, action):
    validate(db, user, asset, data)
    if asset.id is not None:
        # Moving an asset to another direction also needs the right to manage its current one.
        require_manage(user, asset.direction_id)
    for field in FIELDS:
        setattr(asset, field, getattr(data, field))
    if hasattr(data, "status"):
        asset.status = data.status
    db.add(asset)
    db.flush()
    db.add(
        AuditEvent(
            actor_id=user.id,
            action=action,
            entity_id=str(asset.id),
            details={field: getattr(asset, field) for field in [*FIELDS, "status"]},
        )
    )
    return asset


def asset_json(asset, user, parent_name=None):
    return {
        "id": asset.id,
        "name": asset.name,
        "kind": asset.kind,
        "parent_id": asset.parent_id,
        "parent_name": parent_name,
        "direction_id": asset.direction_id,
        "inventory_number": asset.inventory_number,
        "location": asset.location,
        "responsible_id": asset.responsible_id,
        "description": asset.description,
        "status": asset.status,
        "version": asset.version,
        "can_manage": can_manage(user, asset.direction_id),
    }


def check_for_task(db, asset_id, direction_id):
    """A task may reference an active asset of its direction (or one without a direction)."""
    if asset_id is None:
        return
    asset = db.get(Asset, asset_id)
    if not asset or asset.status != "active":
        raise HTTPException(422, "Объект не найден или списан")
    if asset.direction_id and asset.direction_id != direction_id:
        raise HTTPException(422, "Объект относится к другому направлению")
