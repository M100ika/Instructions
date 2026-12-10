"""Changes to existing employees. Guards keep open work, routing rules and admin access valid."""

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, text

from . import service
from .duty import DUTY_ROLES
from .models import (
    AuditEvent,
    AuthSession,
    Direction,
    DutyHandover,
    DutyShift,
    MaintenancePlan,
    RoutingRule,
    Task,
    User,
    now,
)
from .security import passwords

OPEN = ["new", "assigned", "in_progress", "awaiting_review", "rework"]
# Roles that may hold each place in an open task (mirrors service.assign/transfer).
PLACES = {
    "assignee_id": ({"senior", "engineer", "technician", "lab"}, "исполнителем"),
    "reviewer_id": ({"senior", "engineer"}, "проверяющим"),
    "responsible_senior_id": ({"senior"}, "ответственным старшим"),
}


def lock_admin_access(db, actor_id):
    # Serialize access changes, then recheck the actor: two administrators must not
    # concurrently disable/demote each other and leave the installation without one.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('ets:staff-access'))"))
    actor = db.scalar(select(User).where(User.id == actor_id).execution_options(populate_existing=True))
    if not actor or not actor.active or actor.role != "admin":
        raise HTTPException(403, "Права администратора изменились. Войдите снова")


def open_count(db, field, user_id, direction_ids=None):
    query = (
        select(func.count()).select_from(Task).where(getattr(Task, field) == user_id, Task.status.in_(OPEN))
    )
    if direction_ids is not None:
        query = query.where(Task.direction_id.in_(direction_ids))
    return db.scalar(query)


def update(db, actor, user, data):
    ids = set(data.direction_ids)
    groups = list(db.scalars(select(Direction).where(Direction.id.in_(ids))))
    if len(groups) != len(ids) or (data.role != "admin" and not ids):
        raise HTTPException(422, "Выберите существующее направление")
    if user.id == actor.id and data.role != user.role:
        raise HTTPException(422, "Нельзя изменить собственную роль")
    if user.role == "admin" and data.role != "admin":
        others = db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == "admin", User.active.is_(True), User.id != user.id)
        )
        if not others:
            raise HTTPException(409, "В системе должен остаться активный администратор")
    removed = service.directions(user) - ids
    for field, (roles, place) in PLACES.items():
        if data.role not in roles and (count := open_count(db, field, user.id)):
            raise HTTPException(
                409, f"Сотрудник назначен {place} в открытых задачах ({count}); новая роль этого не допускает"
            )
        if removed and (count := open_count(db, field, user.id, removed)):
            raise HTTPException(
                409,
                f"В снимаемых направлениях сотрудник назначен {place} в открытых задачах ({count}); "
                "сначала переназначьте их",
            )
    # A role change must not let a lab employee finish previously unreviewed work.
    if data.role == "lab" and db.scalar(
        select(Task.id)
        .where(
            Task.assignee_id == user.id,
            Task.status.in_(OPEN),
            or_(Task.requires_review.is_(False), Task.reviewer_id.is_(None)),
        )
        .limit(1)
    ):
        raise HTTPException(409, "Сначала назначьте проверяющего в открытых задачах будущего лаборанта")

    pending = select(DutyHandover.shift_id).where(
        DutyHandover.to_user_id == user.id, DutyHandover.status == "pending"
    )
    shifts = select(DutyShift.id).where(
        DutyShift.status == "scheduled",
        DutyShift.ends_at > now(),
        or_(DutyShift.user_id == user.id, DutyShift.id.in_(pending)),
    )
    if data.role in DUTY_ROLES:
        shifts = shifts.where(DutyShift.direction_id.in_(removed))
    if db.scalar(shifts.limit(1)):
        raise HTTPException(
            409, "Сначала переназначьте будущие и текущие дежурства или отмените передачу смены"
        )

    # Paused plans are revalidated when resumed; active plans must remain executable.
    for field, (roles, place) in PLACES.items():
        plans = select(MaintenancePlan.id).where(
            MaintenancePlan.paused.is_(False),
            getattr(MaintenancePlan, field) == user.id,
        )
        if data.role in roles:
            plans = plans.where(MaintenancePlan.direction_id.in_(removed))
        if db.scalar(plans.limit(1)):
            raise HTTPException(
                409, f"Сотрудник назначен {place} в активном плане ТО; измените или приостановите план"
            )
    if data.role == "lab" and db.scalar(
        select(MaintenancePlan.id)
        .where(
            MaintenancePlan.paused.is_(False),
            MaintenancePlan.assignee_id == user.id,
            MaintenancePlan.reviewer_id.is_(None),
        )
        .limit(1)
    ):
        raise HTTPException(409, "Сначала назначьте проверяющего в плане ТО будущего лаборанта")

    rules = (
        select(func.count())
        .select_from(RoutingRule)
        .where(RoutingRule.active.is_(True), RoutingRule.responsible_senior_id == user.id)
    )
    if data.role != "senior" and (count := db.scalar(rules)):
        raise HTTPException(
            409, f"Сотрудник — получатель в активных правилах маршрутизации ({count}); измените их"
        )
    if removed and (count := db.scalar(rules.where(RoutingRule.direction_id.in_(removed)))):
        raise HTTPException(
            409, f"Сотрудник — получатель в активных правилах снимаемых направлений ({count})"
        )
    before = service.user_json(user)
    user.full_name = data.full_name
    user.role = data.role
    user.directions = groups
    db.add(
        AuditEvent(
            actor_id=actor.id,
            action="user_updated",
            entity_id=user.id,
            details={
                "before": {k: before[k] for k in ("full_name", "role", "direction_ids")},
                "after": {"full_name": user.full_name, "role": user.role, "direction_ids": sorted(ids)},
            },
        )
    )


def set_password(db, actor, user, password, keep_session=None):
    """New hash; every other session of the user is revoked immediately."""
    user.password_hash = passwords.hash(password)
    query = delete(AuthSession).where(AuthSession.user_id == user.id)
    if keep_session is not None:
        query = query.where(AuthSession.token_hash != keep_session.token_hash)
    db.execute(query)
    action = "password_changed" if actor.id == user.id else "password_reset"
    db.add(AuditEvent(actor_id=actor.id, action=action, entity_id=user.id, details={}))
