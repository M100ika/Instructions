"""Emergency calls: the on-duty employee is called; unanswered calls escalate to backup, then senior.

Delivery (Telegram outbox), acceptance (this module) and the start of work (task status) are
separate facts. Acceptance is idempotent: repeating it — from the cabinet or a Telegram button —
never changes the task twice. Changing who is on duty does not reassign accepted tasks.
"""

from datetime import timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select

from . import service
from .config import settings
from .db import SessionLocal
from .errors import IntegrationError
from .models import DutyCall, DutyShift, IntegrationCommand, Task, TaskEvent, TelegramLink, User, now
from .telegram import TelegramSettings

LEVELS = {0: "основной дежурный", 1: "резервный дежурный", 2: "старший направления"}
OPEN_TASK = {"new", "assigned", "in_progress", "awaiting_review", "rework"}
DUTY_ROLES = {"senior", "engineer", "technician"}


def on_duty(db, direction_id, kind):
    moment = now()
    return db.scalar(
        select(DutyShift.user_id).where(
            DutyShift.direction_id == direction_id,
            DutyShift.kind == kind,
            DutyShift.status == "scheduled",
            DutyShift.starts_at <= moment,
            DutyShift.ends_at > moment,
        )
    )


def reachable(db, user_id, direction_id, roles):
    user = db.get(User, user_id) if user_id else None
    return bool(user and user.active and user.role in roles and direction_id in service.directions(user))


def candidate(db, task, level):
    if level < 2:
        user_id = on_duty(db, task.direction_id, "primary" if level == 0 else "backup")
        return user_id if reachable(db, user_id, task.direction_id, DUTY_ROLES) else None
    if reachable(db, task.responsible_senior_id, task.direction_id, {"senior"}):
        return task.responsible_senior_id
    seniors = db.scalars(
        select(User).where(User.role == "senior", User.active.is_(True)).order_by(User.full_name)
    )
    return next((u.id for u in seniors if task.direction_id in service.directions(u)), None)


def record(db, task, actor_id, action, details):
    db.add(TaskEvent(task_id=task.id, actor_id=actor_id, action=action, details=details))


def call_text(task, call):
    deadline = call.deadline.astimezone(ZoneInfo(settings().duty_timezone))
    lines = [f"Аварийный вызов ИТС НУ · задача № {task.id}", task.title]
    if task.location:
        lines.append(f"Помещение: {task.location}")
    lines.append(f"Примите вызов кнопкой ниже или в кабинете до {deadline:%H:%M}.")
    lines.append(f"Открыть: {settings().public_origin.rstrip('/')}/?task={task.id}")
    return "\n".join(lines)


def notify(db, call, task):
    """Telegram is optional: without a link the call is visible in the cabinet only."""
    try:
        TelegramSettings().check()
    except IntegrationError:
        return
    if not db.get(TelegramLink, call.user_id):
        return
    if db.scalar(
        select(IntegrationCommand.id).where(
            IntegrationCommand.kind == "telegram_message",
            IntegrationCommand.task_id == task.id,
            IntegrationCommand.recipient_id == call.user_id,
            IntegrationCommand.status.in_(["pending", "sending", "unknown"]),
        )
    ):
        return
    button = {"inline_keyboard": [[{"text": "Принять вызов", "callback_data": f"call:{call.id}"}]]}
    db.add(
        IntegrationCommand(
            kind="telegram_message",
            task_id=task.id,
            recipient_id=call.user_id,
            payload={"text": call_text(task, call), "reply_markup": button},
        )
    )


def start(db, task, actor_id, level=0):
    """Call the first reachable person from `level` on. Returns the call or None."""
    for current in range(level, 3):
        user_id = candidate(db, task, current)
        if user_id is None:
            record(db, task, None, "duty_call_skipped", {"level": current})
            continue
        call = DutyCall(
            task_id=task.id,
            level=current,
            user_id=user_id,
            deadline=now() + timedelta(minutes=settings().duty_accept_minutes),
            created_by=actor_id,
        )
        db.add(call)
        db.flush()
        record(db, task, actor_id, "duty_call", {"call_id": call.id, "level": current, "user_id": user_id})
        notify(db, call, task)
        return call
    record(db, task, None, "duty_call_nobody", {})
    return None


def request(db, user, task):
    service.require_manager(user, task)
    if task.status not in OPEN_TASK:
        raise HTTPException(409, "Задача уже завершена")
    if db.scalar(select(DutyCall.id).where(DutyCall.task_id == task.id, DutyCall.status == "calling")):
        raise HTTPException(409, "Вызов по задаче уже идёт")
    return start(db, task, user.id)


def locked_call(db, call_id):
    call = db.scalar(select(DutyCall).where(DutyCall.id == call_id).with_for_update())
    if not call:
        raise HTTPException(404, "Вызов не найден")
    return call


def accept(db, user, call_id, via="cabinet"):
    call = locked_call(db, call_id)
    if call.user_id != user.id:
        raise HTTPException(403, "Вызов адресован другому сотруднику")
    if call.status == "accepted":
        return call, False
    if call.status != "calling":
        raise HTTPException(409, "Вызов уже не активен")
    task = db.scalar(select(Task).where(Task.id == call.task_id).with_for_update())
    call.status = "accepted"
    call.accepted_at = now()
    assigned = False
    # Take an unassigned open task; never override someone already assigned.
    if (
        task.status in OPEN_TASK
        and task.assignee_id is None
        and not task.requires_review
        and reachable(db, user.id, task.direction_id, DUTY_ROLES)
    ):
        task.assignee_id = user.id
        if task.status == "new":
            task.status = "assigned"
        assigned = True
    record(db, task, user.id, "duty_call_accepted", {"call_id": call.id, "via": via, "assigned": assigned})
    return call, True


def cancel(db, user, call_id):
    call = locked_call(db, call_id)
    task = db.get(Task, call.task_id)
    service.require_manager(user, task)
    if call.status != "calling":
        raise HTTPException(409, "Вызов уже не активен")
    call.status = "cancelled"
    record(db, task, user.id, "duty_call_cancelled", {"call_id": call.id})
    return call


def escalate_due():
    """Scheduler: expire unanswered calls and call the next level (backup, then senior)."""
    with SessionLocal() as db:
        due = db.scalars(
            select(DutyCall)
            .where(DutyCall.status == "calling", DutyCall.deadline < now())
            .order_by(DutyCall.deadline)
            .with_for_update(skip_locked=True)
        ).all()
        for call in due:
            call.status = "expired"
            task = db.scalar(select(Task).where(Task.id == call.task_id).with_for_update())
            record(db, task, None, "duty_call_expired", {"call_id": call.id, "level": call.level})
            db.flush()
            if task.status in OPEN_TASK and call.level < 2:
                start(db, task, None, call.level + 1)
            elif task.status in OPEN_TASK:
                record(db, task, None, "duty_call_nobody", {})
        db.commit()
        return len(due)


def call_json(call, user):
    return {
        "id": call.id,
        "level": call.level,
        "user_id": call.user_id,
        "status": call.status,
        "deadline": call.deadline,
        "accepted_at": call.accepted_at,
        "created_at": call.created_at,
        "can_accept": call.status == "calling" and call.user_id == user.id,
    }
