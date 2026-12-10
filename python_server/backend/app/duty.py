"""Duty shifts: schedule, overlaps, gaps, check-in and handover.

The database stores UTC; people enter and read local time of settings().duty_timezone.
Writes for one direction are serialized with a transaction-level advisory lock, so the
overlap check cannot race.
"""

import hashlib
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, text

from . import service
from .config import settings
from .models import Direction, DutyEvent, DutyHandover, DutyShift, Membership, User, now

DUTY_ROLES = {"senior", "engineer", "technician"}
KIND = {"primary": "основная", "backup": "резервная"}
CHECK_IN_EARLY = timedelta(minutes=30)
MAX_SHIFT = timedelta(hours=72)


def zone():
    return ZoneInfo(settings().duty_timezone)


def parse_local(value):
    """'2026-10-01T09:00' in the duty zone -> aware UTC datetime."""
    try:
        naive = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise HTTPException(422, "Укажите дату и время в формате ГГГГ-ММ-ДДTЧЧ:ММ") from None
    if naive.tzinfo is not None:
        raise HTTPException(422, "Время указывается по часовому поясу графика, без смещения")
    return naive.replace(tzinfo=zone()).astimezone(UTC)


def local(value):
    return value.astimezone(zone()).strftime("%d.%m %H:%M")


def lock_direction(db, direction_id):
    key = int.from_bytes(hashlib.sha256(f"duty:{direction_id}".encode()).digest()[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def can_manage(user, direction_id):
    return user.role == "admin" or (user.role == "senior" and direction_id in service.directions(user))


def require_manage(user, direction_id):
    if not can_manage(user, direction_id):
        raise HTTPException(403, "Графиком направления управляет его старший или администратор")


def can_see(user, direction_id):
    return user.role in {"admin", "senior"} or direction_id in service.directions(user)


def visible_shift(db, user, shift_id, lock=False):
    query = select(DutyShift).where(DutyShift.id == shift_id)
    shift = db.scalar(query.with_for_update() if lock else query)
    if not shift or not can_see(user, shift.direction_id):
        raise HTTPException(404, "Смена не найдена")
    return shift


def eligible(db, user_id, direction_id):
    return service.member(db, user_id, direction_id, DUTY_ROLES)


def event(db, direction_id, shift_id, actor, action, details):
    db.flush()
    db.add(
        DutyEvent(
            direction_id=direction_id,
            shift_id=shift_id,
            actor_id=actor.id if actor else None,
            action=action,
            details=details,
        )
    )


def check_free(db, direction_id, user_id, kind, starts, ends, ignore=0):
    overlapping = db.scalars(
        select(DutyShift).where(
            DutyShift.direction_id == direction_id,
            DutyShift.status == "scheduled",
            DutyShift.starts_at < ends,
            DutyShift.ends_at > starts,
            DutyShift.id != ignore,
        )
    )
    for other in overlapping:
        if other.kind == kind:
            raise HTTPException(
                409,
                f"Пересечение с другой {KIND[kind]} сменой ({local(other.starts_at)}–{local(other.ends_at)})",
            )
        if other.user_id == user_id:
            raise HTTPException(409, "Сотрудник уже дежурит в это время в этом направлении")


def shift_json(shift, user):
    manage = can_manage(user, shift.direction_id)
    running = shift.status == "scheduled" and shift.starts_at <= now() < shift.ends_at
    return {
        "id": shift.id,
        "direction_id": shift.direction_id,
        "user_id": shift.user_id,
        "kind": shift.kind,
        "starts_at": shift.starts_at,
        "ends_at": shift.ends_at,
        "status": shift.status,
        "checked_in_at": shift.checked_in_at,
        "note": shift.note,
        "version": shift.version,
        "running": running,
        "capabilities": {
            "cancel": manage and shift.status == "scheduled" and shift.ends_at > now(),
            "force": manage and shift.status == "scheduled" and shift.ends_at > now(),
            "handover": (manage or shift.user_id == user.id)
            and shift.status == "scheduled"
            and shift.ends_at > now(),
            "check_in": shift.user_id == user.id
            and shift.status == "scheduled"
            and shift.checked_in_at is None
            and shift.starts_at - CHECK_IN_EARLY <= now() < shift.ends_at,
        },
    }


def create(db, user, data):
    require_manage(user, data.direction_id)
    service.direction(db, data.direction_id)
    eligible(db, data.user_id, data.direction_id)
    starts, ends = parse_local(data.starts_local), parse_local(data.ends_local)
    if ends <= starts:
        raise HTTPException(422, "Окончание смены должно быть позже начала")
    if ends - starts > MAX_SHIFT:
        raise HTTPException(422, "Смена не может быть длиннее 72 часов")
    if ends <= now():
        raise HTTPException(422, "Нельзя добавить смену, которая уже закончилась")
    lock_direction(db, data.direction_id)
    check_free(db, data.direction_id, data.user_id, data.kind, starts, ends)
    shift = DutyShift(
        direction_id=data.direction_id,
        user_id=data.user_id,
        kind=data.kind,
        starts_at=starts,
        ends_at=ends,
        note=data.note,
        created_by=user.id,
    )
    db.add(shift)
    db.flush()
    event(
        db,
        shift.direction_id,
        shift.id,
        user,
        "shift_created",
        {
            "user_id": shift.user_id,
            "kind": shift.kind,
            "starts_at": starts.isoformat(),
            "ends_at": ends.isoformat(),
        },
    )
    return shift


def close_pending(db, shift, actor, status="cancelled"):
    for handover in db.scalars(
        select(DutyHandover).where(DutyHandover.shift_id == shift.id, DutyHandover.status == "pending")
    ):
        handover.status = status
        handover.decided_at = now()
        event(db, shift.direction_id, shift.id, actor, "handover_cancelled", {"handover_id": handover.id})


def cancel(db, user, shift, data):
    require_manage(user, shift.direction_id)
    service.check_version(shift, data.version)
    lock_direction(db, shift.direction_id)
    if shift.status != "scheduled" or shift.ends_at <= now():
        raise HTTPException(409, "Смена уже отменена или закончилась")
    close_pending(db, shift, user)
    if shift.starts_at <= now():
        # The past part really happened: end the shift now instead of erasing it.
        if not data.reason:
            raise HTTPException(422, "Для досрочного завершения начавшейся смены укажите причину")
        shift.ends_at = now()
        action = "shift_ended_early"
    else:
        shift.status = "cancelled"
        action = "shift_cancelled"
    event(db, shift.direction_id, shift.id, user, action, {"user_id": shift.user_id, "reason": data.reason})


def reassign(db, shift, to_user_id, at, actor, action, details):
    """Give the shift from `at` on to another employee. The past part stays with the previous one."""
    at = max(at, shift.starts_at)
    if at >= shift.ends_at:
        raise HTTPException(409, "Смена уже закончилась")
    if to_user_id == shift.user_id:
        raise HTTPException(422, "Выберите другого сотрудника")
    eligible(db, to_user_id, shift.direction_id)
    check_free(db, shift.direction_id, to_user_id, shift.kind, at, shift.ends_at, ignore=shift.id)
    previous = shift.user_id
    if at <= shift.starts_at:
        shift.user_id = to_user_id
        shift.checked_in_at = None
        target = shift
    else:
        target = DutyShift(
            direction_id=shift.direction_id,
            user_id=to_user_id,
            kind=shift.kind,
            starts_at=at,
            ends_at=shift.ends_at,
            note=shift.note,
            created_by=actor.id,
        )
        shift.ends_at = at
        db.add(target)
        db.flush()
    event(
        db,
        shift.direction_id,
        target.id,
        actor,
        action,
        {"from_user_id": previous, "to_user_id": to_user_id, "at": at.isoformat(), **details},
    )
    return target


def moment(shift, at_local):
    at = parse_local(at_local) if at_local else max(now(), shift.starts_at)
    if not shift.starts_at <= at < shift.ends_at:
        raise HTTPException(422, "Момент передачи должен быть внутри смены")
    return at


def request_handover(db, user, shift, data):
    if user.id != shift.user_id and not can_manage(user, shift.direction_id):
        raise HTTPException(403, "Передать смену может дежурный или старший направления")
    if shift.status != "scheduled" or shift.ends_at <= now():
        raise HTTPException(409, "Смена уже отменена или закончилась")
    if data.to_user_id == shift.user_id:
        raise HTTPException(422, "Выберите другого сотрудника")
    eligible(db, data.to_user_id, shift.direction_id)
    at = moment(shift, data.at_local)
    lock_direction(db, shift.direction_id)
    if db.scalar(
        select(DutyHandover.id).where(DutyHandover.shift_id == shift.id, DutyHandover.status == "pending")
    ):
        raise HTTPException(409, "По этой смене уже ожидается передача")
    handover = DutyHandover(
        shift_id=shift.id,
        from_user_id=shift.user_id,
        to_user_id=data.to_user_id,
        at=at,
        requested_by=user.id,
        reason=data.reason,
    )
    db.add(handover)
    event(
        db,
        shift.direction_id,
        shift.id,
        user,
        "handover_requested",
        {"from_user_id": shift.user_id, "to_user_id": data.to_user_id, "reason": data.reason},
    )
    return handover


def decide(db, user, handover_id, action):
    handover = db.scalar(select(DutyHandover).where(DutyHandover.id == handover_id).with_for_update())
    if not handover:
        raise HTTPException(404, "Передача не найдена")
    shift = db.scalar(select(DutyShift).where(DutyShift.id == handover.shift_id).with_for_update())
    if handover.status != "pending":
        raise HTTPException(409, "Передача уже рассмотрена")
    if action in {"accept", "decline"} and user.id != handover.to_user_id:
        raise HTTPException(403, "Ответить на передачу может только заменяющий сотрудник")
    if (
        action == "cancel"
        and user.id not in {handover.requested_by, handover.from_user_id}
        and not can_manage(user, shift.direction_id)
    ):
        raise HTTPException(403, "Отменить передачу может её автор, дежурный или старший")
    lock_direction(db, shift.direction_id)
    handover.decided_at = now()
    if action == "accept":
        if shift.status != "scheduled" or shift.user_id != handover.from_user_id or shift.ends_at <= now():
            handover.status = "cancelled"
            db.flush()
            raise HTTPException(409, "Смена изменилась после запроса; передачу нужно запросить заново")
        # Until acceptance the previous employee stays responsible: take over from now at the earliest.
        reassign(
            db,
            shift,
            handover.to_user_id,
            max(handover.at, now()),
            user,
            "handover_accepted",
            {"handover_id": handover.id, "reason": handover.reason},
        )
        handover.status = "accepted"
    else:
        handover.status = "declined" if action == "decline" else "cancelled"
        event(
            db,
            shift.direction_id,
            shift.id,
            user,
            "handover_declined" if action == "decline" else "handover_cancelled",
            {"handover_id": handover.id},
        )
    return handover


def force(db, user, shift, data):
    require_manage(user, shift.direction_id)
    if shift.status != "scheduled" or shift.ends_at <= now():
        raise HTTPException(409, "Смена уже отменена или закончилась")
    at = moment(shift, data.at_local)
    lock_direction(db, shift.direction_id)
    close_pending(db, shift, user)
    return reassign(db, shift, data.to_user_id, at, user, "shift_forced", {"reason": data.reason})


def check_in(db, user, shift):
    if shift.user_id != user.id:
        raise HTTPException(403, "Отметиться может только дежурный этой смены")
    if shift.status != "scheduled" or not shift.starts_at - CHECK_IN_EARLY <= now() < shift.ends_at:
        raise HTTPException(409, "Отметиться можно за 30 минут до начала и до конца смены")
    if shift.checked_in_at is None:
        shift.checked_in_at = now()
        event(db, shift.direction_id, shift.id, user, "checked_in", {})


def gaps(shifts, start, end):
    """Holes inside the schedule: uncovered time between primary shifts within [start, end)."""
    result, covered = [], None
    for shift in sorted((s for s in shifts if s.kind == "primary"), key=lambda s: s.starts_at):
        if covered is not None and shift.starts_at > covered:
            left, right = max(covered, start), min(shift.starts_at, end)
            if left < right:
                result.append({"starts_at": left, "ends_at": right})
        covered = shift.ends_at if covered is None else max(covered, shift.ends_at)
    return result


def overview(db, user, start_day: date, days: int):
    start = datetime.combine(start_day, time()).replace(tzinfo=zone()).astimezone(UTC)
    end = start + timedelta(days=days)
    moment_now = now()
    directions = [d for d in db.scalars(select(Direction).order_by(Direction.name)) if can_see(user, d.id)]
    ids = [d.id for d in directions]
    shifts = db.scalars(
        select(DutyShift)
        .where(
            DutyShift.direction_id.in_(ids),
            DutyShift.status == "scheduled",
            DutyShift.starts_at < max(end, moment_now),
            DutyShift.ends_at > min(start, moment_now),
        )
        .order_by(DutyShift.starts_at)
    ).all()
    # Pending handovers regardless of the viewed week: the replacement must see what to accept.
    handovers = [
        (h, direction_id)
        for h, direction_id in db.execute(
            select(DutyHandover, DutyShift.direction_id)
            .join(DutyShift, DutyShift.id == DutyHandover.shift_id)
            .where(DutyHandover.status == "pending", DutyShift.direction_id.in_(ids))
            .order_by(DutyHandover.at)
        )
        if user.id in {h.to_user_id, h.from_user_id, h.requested_by} or can_manage(user, direction_id)
    ]
    # Duty-eligible colleagues of the visible directions (names only, no logins).
    members = db.execute(
        select(Membership.direction_id, User.id, User.full_name, User.role)
        .join(User, User.id == Membership.user_id)
        .where(Membership.direction_id.in_(ids), User.active.is_(True), User.role.in_(DUTY_ROLES))
        .order_by(User.full_name)
    ).all()
    people = {uid: name for _, uid, name, _ in members}
    referenced = {s.user_id for s in shifts} | {
        uid for h, _ in handovers for uid in (h.from_user_id, h.to_user_id, h.requested_by)
    }
    missing = referenced - people.keys()
    if missing:
        people.update(dict(db.execute(select(User.id, User.full_name).where(User.id.in_(missing))).all()))
    result = []
    for direction in directions:
        mine = [s for s in shifts if s.direction_id == direction.id]
        window = [s for s in mine if s.starts_at < end and s.ends_at > start]
        current = {
            kind: next(
                (
                    shift_json(s, user)
                    for s in mine
                    if s.kind == kind and s.starts_at <= moment_now < s.ends_at
                ),
                None,
            )
            for kind in ("primary", "backup")
        }
        result.append(
            {
                "id": direction.id,
                "name": direction.name,
                "can_manage": can_manage(user, direction.id),
                "members": [
                    {"id": uid, "role": role}
                    for direction_id, uid, _, role in members
                    if direction_id == direction.id
                ],
                "now": current,
                "gaps": gaps(window, start, end),
                "shifts": [shift_json(s, user) for s in window],
            }
        )
    return {
        "timezone": settings().duty_timezone,
        "people": people,
        "start": start,
        "end": end,
        "directions": result,
        "handovers": [
            {
                "id": h.id,
                "shift_id": h.shift_id,
                "direction_id": direction_id,
                "from_user_id": h.from_user_id,
                "to_user_id": h.to_user_id,
                "requested_by": h.requested_by,
                "at": h.at,
                "reason": h.reason,
                "can_accept": h.to_user_id == user.id,
            }
            for h, direction_id in handovers
        ],
    }
