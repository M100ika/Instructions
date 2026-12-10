"""Planned maintenance: plans generate one task per period with a checklist snapshot.

Periods are local dates in settings().duty_timezone; a period starts at the plan's start
time. The unique (plan, period) row plus `last_period` make generation idempotent across
repeated scheduler ticks and worker restarts. Each plan is processed in its own transaction.
"""

import calendar
import logging
from datetime import UTC, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from . import service
from .db import SessionLocal
from .duty import zone
from .models import (
    Asset,
    ChecklistInstance,
    ChecklistTemplate,
    ChecklistTemplateVersion,
    DutyShift,
    MaintenancePlan,
    MaintenanceRun,
    Task,
    TaskEvent,
    User,
    now,
)

log = logging.getLogger("ets.maintenance")
ASSIGNEE_ROLES = {"senior", "engineer", "technician", "lab"}
REVIEWER_ROLES = {"senior", "engineer"}
CATCH_UP_LIMIT = 31
LOOKBACK = timedelta(days=400)
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


# ---- schedule ---------------------------------------------------------------------------


def occurs(plan, day):
    if plan.frequency == "daily":
        return True
    if plan.frequency == "weekly":
        return day.weekday() == plan.weekday
    # A day beyond the month's length means its last day (31 -> 30 April, 28/29 February).
    return day.day == min(plan.month_day, calendar.monthrange(day.year, day.month)[1])


def moment(plan, day):
    return datetime.combine(day, time.fromisoformat(plan.start_time)).replace(tzinfo=zone()).astimezone(UTC)


def due_periods(plan, current):
    today = current.astimezone(zone()).date()
    first = plan.starts_on
    if plan.last_period:
        first = max(first, plan.last_period + timedelta(days=1))
    first = max(first, today - LOOKBACK)
    days = (first + timedelta(days=n) for n in range((today - first).days + 1))
    return [day for day in days if occurs(plan, day) and moment(plan, day) <= current]


def next_moment(plan, current):
    """Start of the first period not processed yet (in the past means: generated on the next tick)."""
    day = plan.starts_on if plan.last_period is None else plan.last_period + timedelta(days=1)
    day = max(day, current.astimezone(zone()).date() - LOOKBACK)
    for _ in range(800):
        if occurs(plan, day):
            return moment(plan, day)
        day += timedelta(days=1)
    return None


# ---- generation -------------------------------------------------------------------------


def eligible(db, user_id, direction_id, roles):
    user = db.get(User, user_id) if user_id else None
    return bool(user and user.active and user.role in roles and direction_id in service.directions(user))


def resolve_assignee(db, plan, starts):
    """Returns (user_id or None, explanation for the history)."""
    if plan.assignee_mode == "senior":
        return None, "Исполнителя назначит старший"
    if plan.assignee_mode == "on_duty":
        candidate = db.scalar(
            select(DutyShift.user_id).where(
                DutyShift.direction_id == plan.direction_id,
                DutyShift.kind == "primary",
                DutyShift.status == "scheduled",
                DutyShift.starts_at <= starts,
                DutyShift.ends_at > starts,
            )
        )
        if candidate is None:
            return None, "На начало периода нет дежурного; исполнителя назначит старший"
    else:
        candidate = plan.assignee_id
    if not eligible(db, candidate, plan.direction_id, ASSIGNEE_ROLES):
        return None, "Исполнитель плана недоступен; исполнителя назначит старший"
    if candidate == plan.reviewer_id:
        return None, "Исполнитель совпадает с проверяющим; исполнителя назначит старший"
    if db.get(User, candidate).role == "lab" and not plan.reviewer_id:
        return None, "Лаборанту нужен проверяющий; исполнителя назначит старший"
    return candidate, ""


def latest_version(db, template_id):
    return db.scalar(
        select(ChecklistTemplateVersion)
        .where(ChecklistTemplateVersion.template_id == template_id)
        .order_by(ChecklistTemplateVersion.number.desc())
        .limit(1)
    )


def claim_period(db, plan, day, status, reason=""):
    """Insert the (plan, period) row once; returns its id or None if it already exists."""
    return db.scalar(
        insert(MaintenanceRun)
        .values(plan_id=plan.id, period=day, status=status, reason=reason, created_at=now())
        .on_conflict_do_nothing(index_elements=["plan_id", "period"])
        .returning(MaintenanceRun.id)
    )


def issue(db, plan, day):
    asset = db.get(Asset, plan.asset_id)
    if asset.status != "active":
        claim_period(db, plan, day, "skipped", "Объект списан")
        return None
    run_id = claim_period(db, plan, day, "created")
    if run_id is None:
        return None
    starts = moment(plan, day)
    assignee, note = resolve_assignee(db, plan, starts)
    reviewer = plan.reviewer_id if eligible(db, plan.reviewer_id, plan.direction_id, REVIEWER_ROLES) else None
    task = Task(
        title=f"ТО: {plan.title} · {day:%d.%m.%Y}",
        description=f"Плановое ТО по плану № {plan.id}. Срок выполнения — {plan.due_hours} ч от начала периода.",
        location=asset.location[:200],
        kind="maintenance",
        status="assigned" if assignee else "new",
        direction_id=plan.direction_id,
        responsible_senior_id=plan.responsible_senior_id,
        assignee_id=assignee,
        reviewer_id=reviewer,
        requires_review=plan.reviewer_id is not None,
        asset_id=asset.id,
        due_at=starts + timedelta(hours=plan.due_hours),
        created_by=None,
    )
    db.add(task)
    db.flush()
    db.get(MaintenanceRun, run_id).task_id = task.id
    details = {"plan_id": plan.id, "period": day.isoformat(), "note": note}
    db.add(TaskEvent(task_id=task.id, actor_id=None, action="maintenance_created", details=details))
    if plan.template_id and (version := latest_version(db, plan.template_id)):
        db.add(
            ChecklistInstance(
                task_id=task.id,
                template_version_id=version.id,
                items=version.items,
                results=[{"done": False, "note": ""} for _ in version.items],
            )
        )
    return task


def process_plan(db, plan, current):
    periods = due_periods(plan, current)
    if not periods:
        return 0
    if plan.missed_policy == "latest":
        chosen, missed = periods[-1:], periods[:-1]
    else:
        chosen, missed = periods[-CATCH_UP_LIMIT:], periods[:-CATCH_UP_LIMIT]
    for day in missed:
        claim_period(db, plan, day, "skipped", "Пропущенный период: по политике плана задача не создаётся")
    created = sum(1 for day in chosen if issue(db, plan, day))
    plan.last_period = periods[-1]
    return created


def generate_due(current=None):
    """Scheduler entry point. A failing plan is logged and does not block the others."""
    current = current or now()
    created = 0
    with SessionLocal() as db:
        ids = db.scalars(select(MaintenancePlan.id).where(MaintenancePlan.paused.is_(False))).all()
    for plan_id in ids:
        with SessionLocal() as db:
            try:
                plan = db.scalar(
                    select(MaintenancePlan)
                    .where(MaintenancePlan.id == plan_id, MaintenancePlan.paused.is_(False))
                    .with_for_update(skip_locked=True)
                )
                if plan is None:
                    continue
                created += process_plan(db, plan, current)
                db.commit()
            except Exception:
                db.rollback()
                log.exception("Maintenance plan %s was not processed", plan_id)
    return created


# ---- plans and templates ----------------------------------------------------------------


def can_manage(user, direction_id):
    return user.role == "admin" or (user.role == "senior" and direction_id in service.directions(user))


def require_manage(user, direction_id):
    if not can_manage(user, direction_id):
        raise HTTPException(403, "Планами и чек-листами направления управляет его старший или администратор")


def validate_plan(db, user, data):
    require_manage(user, data.direction_id)
    service.direction(db, data.direction_id)
    asset = db.get(Asset, data.asset_id)
    if not asset or asset.status != "active":
        raise HTTPException(422, "Объект не найден или списан")
    if asset.direction_id and asset.direction_id != data.direction_id:
        raise HTTPException(422, "Объект относится к другому направлению")
    if (data.frequency == "weekly") != (data.weekday is not None):
        raise HTTPException(422, "Для еженедельного плана укажите день недели")
    if (data.frequency == "monthly") != (data.month_day is not None):
        raise HTTPException(422, "Для ежемесячного плана укажите число месяца")
    service.member(db, data.responsible_senior_id, data.direction_id, {"senior"})
    if data.assignee_mode == "fixed":
        if not data.assignee_id:
            raise HTTPException(422, "Укажите исполнителя плана")
        service.member(db, data.assignee_id, data.direction_id, ASSIGNEE_ROLES)
    if data.reviewer_id:
        service.member(db, data.reviewer_id, data.direction_id, REVIEWER_ROLES)
        if data.assignee_mode == "fixed" and data.reviewer_id == data.assignee_id:
            raise HTTPException(422, "Самопроверка запрещена")
    if (
        data.assignee_mode == "fixed"
        and db.get(User, data.assignee_id).role == "lab"
        and not data.reviewer_id
    ):
        raise HTTPException(422, "Работе лаборанта нужен проверяющий")
    if data.template_id is not None:
        template = db.get(ChecklistTemplate, data.template_id)
        if not template or template.direction_id != data.direction_id:
            raise HTTPException(422, "Шаблон чек-листа относится к другому направлению")


PLAN_FIELDS = [
    "title",
    "asset_id",
    "direction_id",
    "frequency",
    "weekday",
    "month_day",
    "start_time",
    "starts_on",
    "due_hours",
    "assignee_mode",
    "assignee_id",
    "reviewer_id",
    "responsible_senior_id",
    "template_id",
    "missed_policy",
]


def save_plan(db, user, plan, data):
    validate_plan(db, user, data)
    if plan.id is not None:
        require_manage(user, plan.direction_id)
    for field in PLAN_FIELDS:
        setattr(plan, field, getattr(data, field))
    if data.assignee_mode != "fixed":
        plan.assignee_id = None
    db.add(plan)
    db.flush()
    return plan


def set_paused(db, user, plan, paused):
    require_manage(user, plan.direction_id)
    if plan.paused and not paused:
        validate_plan(db, user, plan)
        # Periods that started during the pause are not caught up after resuming.
        yesterday = now().astimezone(zone()).date() - timedelta(days=1)
        plan.last_period = max(plan.last_period or yesterday, yesterday)
    plan.paused = paused


def schedule_text(plan):
    if plan.frequency == "daily":
        rule = "ежедневно"
    elif plan.frequency == "weekly":
        rule = f"еженедельно, {WEEKDAYS[plan.weekday]}"
    else:
        rule = f"ежемесячно, {plan.month_day}-го" + (" (или последний день)" if plan.month_day > 28 else "")
    return f"{rule} в {plan.start_time}"


def plan_json(db, plan, user):
    asset = db.get(Asset, plan.asset_id)
    upcoming = None if plan.paused else next_moment(plan, now())
    return {
        **{field: getattr(plan, field) for field in PLAN_FIELDS},
        "id": plan.id,
        "asset_name": asset.name if asset else None,
        "schedule": schedule_text(plan),
        "paused": plan.paused,
        "last_period": plan.last_period,
        "next_at": upcoming,
        "version": plan.version,
        "can_manage": can_manage(user, plan.direction_id),
    }


def create_template(db, user, data):
    require_manage(user, data.direction_id)
    service.direction(db, data.direction_id)
    template = ChecklistTemplate(name=data.name, direction_id=data.direction_id, created_by=user.id)
    db.add(template)
    db.flush()
    add_version(db, user, template, data.items)
    return template


def add_version(db, user, template, items):
    require_manage(user, template.direction_id)
    previous = latest_version(db, template.id)
    number = previous.number + 1 if previous else 1
    version = ChecklistTemplateVersion(
        template_id=template.id,
        number=number,
        items=[{"text": item.text, "required": item.required} for item in items],
        created_by=user.id,
    )
    db.add(version)
    db.flush()
    return version


# ---- checklist on a task ----------------------------------------------------------------


def checklist_json(checklist, task, user):
    if checklist is None:
        return None
    return {
        "items": checklist.items,
        "results": checklist.results,
        "version": checklist.version,
        "can_edit": task.assignee_id == user.id and task.status in {"assigned", "in_progress", "rework"},
    }


def update_checklist(db, user, task, data):
    checklist = db.scalar(
        select(ChecklistInstance).where(ChecklistInstance.task_id == task.id).with_for_update()
    )
    if checklist is None:
        raise HTTPException(404, "У задачи нет чек-листа")
    if task.assignee_id != user.id or task.status not in {"assigned", "in_progress", "rework"}:
        raise HTTPException(403, "Чек-лист заполняет исполнитель, пока работа не сдана")
    if checklist.version != data.version:
        raise HTTPException(409, "Чек-лист уже изменили. Обновите карточку")
    if len(data.results) != len(checklist.items):
        raise HTTPException(422, "Количество отметок не совпадает с пунктами чек-листа")
    checklist.results = [{"done": r.done, "note": r.note} for r in data.results]
    checklist.updated_by = user.id
    return checklist


def missing_required(db, task_id):
    checklist = db.scalar(select(ChecklistInstance).where(ChecklistInstance.task_id == task_id))
    if checklist is None:
        return 0
    return sum(
        1
        for item, result in zip(checklist.items, checklist.results, strict=True)
        if item.get("required", True) and not result.get("done")
    )
