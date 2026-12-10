from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pwdlib.exceptions import UnknownHashError
from redis import Redis, RedisError
from sqlalchemy import and_, delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, aliased
from sqlalchemy.orm.exc import StaleDataError

from . import (
    assets,
    calls,
    documents,
    duty,
    imports,
    maintenance,
    outbox,
    routing,
    schemas,
    service,
    staff,
    telegram,
)
from .config import settings
from .db import get_db
from .errors import IntegrationError
from .models import (
    Asset,
    AuditEvent,
    AuthSession,
    ChecklistInstance,
    ChecklistTemplate,
    Direction,
    Document,
    DocumentVersion,
    DutyCall,
    DutyEvent,
    ExternalTicket,
    IntegrationAttempt,
    IntegrationCommand,
    MaintenancePlan,
    MaintenanceRun,
    RoutingRule,
    SyncRun,
    SyncState,
    Task,
    TaskEvent,
    TelegramLink,
    TelegramState,
    User,
)
from .operations import check_schema, check_storage
from .security import COOKIE, DUMMY_HASH, check_origin, create_session, current_user, login_limit, passwords
from .telegram import TelegramSettings
from .znuny import ImportFailure, ZnunySettings

app = FastAPI(title="ИТС НУ", docs_url=None, redoc_url=None, openapi_url=None)
DB = Annotated[Session, Depends(get_db)]


def identity(request: Request, db: DB):
    return current_user(request, db)


Identity = Annotated[tuple, Depends(identity)]


def admin(user):
    if user.role != "admin":
        raise HTTPException(403, "Требуются права администратора")


@app.exception_handler(StaleDataError)
async def stale(request, exc):
    return JSONResponse(status_code=409, content={"detail": "Задачу уже изменили. Обновите карточку"})


@app.exception_handler(IntegrityError)
async def integrity(request, exc):
    return JSONResponse(status_code=409, content={"detail": "Запись конфликтует с существующими данными"})


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Pydantic errors normally echo inputs, including passwords. Return locations only.
    return JSONResponse(
        status_code=422,
        content={
            "detail": [
                {"loc": error["loc"], "type": error["type"], "msg": "Некорректное значение"}
                for error in exc.errors()
            ]
        },
    )


@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/ready")
def ready(db: DB):
    try:
        db.execute(text("SELECT 1"))
        check_schema(db)
        check_storage()
        with Redis.from_url(settings().redis_url, socket_timeout=2) as redis:
            redis.ping()
    except (SQLAlchemyError, RedisError, OSError, RuntimeError):
        raise HTTPException(503, "Сервисы недоступны")
    return {"status": "ready"}


@app.post("/api/auth/login")
def login(data: schemas.Login, request: Request, response: Response, db: DB):
    check_origin(request)
    login_limit(data.username.lower(), request.client.host if request.client else "unknown")
    user = db.scalar(select(User).where(User.username == data.username.lower()))
    try:
        valid = passwords.verify(data.password, user.password_hash if user else DUMMY_HASH)
    except UnknownHashError:
        valid = False
    if not user or not valid or not user.active:
        raise HTTPException(401, "Неверный логин или пароль")
    token, session = create_session(db, user)
    db.commit()
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        secure=settings().cookie_secure,
        samesite="strict",
        max_age=settings().session_hours * 3600,
        path="/",
    )
    return {"user": service.user_json(user), "csrf": session.csrf}


@app.get("/api/auth/me")
def me(who: Identity):
    user, session = who
    return {"user": service.user_json(user), "csrf": session.csrf}


@app.post("/api/auth/logout", status_code=204)
def logout(response: Response, db: DB, who: Identity):
    db.delete(who[1])
    db.commit()
    response.delete_cookie(
        COOKIE, path="/", secure=settings().cookie_secure, httponly=True, samesite="strict"
    )


@app.get("/api/directions")
def directions(db: DB, who: Identity):
    return [{"id": d.id, "name": d.name} for d in db.scalars(select(Direction).order_by(Direction.name))]


@app.post("/api/directions", status_code=201)
def create_direction(data: schemas.DirectionCreate, db: DB, who: Identity):
    admin(who[0])
    item = Direction(name=data.name)
    db.add(item)
    db.flush()
    db.add(
        AuditEvent(
            actor_id=who[0].id, action="direction_created", entity_id=item.id, details={"name": item.name}
        )
    )
    db.commit()
    return {"id": item.id, "name": item.name}


@app.get("/api/users")
def users(db: DB, who: Identity):
    user = who[0]
    query = select(User).order_by(User.full_name)
    if user.role not in {"admin", "senior"}:
        # Only names necessary for visible assignments and history.
        visible = select(Task.id).where(service.visibility(user))
        references = (
            select(Task.assignee_id)
            .where(Task.id.in_(visible))
            .union(
                select(Task.reviewer_id).where(Task.id.in_(visible)),
                select(Task.responsible_senior_id).where(Task.id.in_(visible)),
                select(TaskEvent.actor_id).where(TaskEvent.task_id.in_(visible)),
            )
        )
        query = query.where(or_(User.id == user.id, User.id.in_(references)))
    records = []
    for item in db.scalars(query):
        record = service.user_json(item)
        if user.role != "admin":
            record.pop("username")
        records.append(record)
    return records


@app.post("/api/users", status_code=201)
def create_user(data: schemas.UserCreate, db: DB, who: Identity):
    admin(who[0])
    ids = set(data.direction_ids)
    groups = list(db.scalars(select(Direction).where(Direction.id.in_(ids))))
    if len(groups) != len(ids) or (data.role != "admin" and not ids):
        raise HTTPException(422, "Выберите существующее направление")
    item = User(
        username=data.username.lower(),
        full_name=data.full_name,
        role=data.role,
        password_hash=passwords.hash(data.password),
        directions=groups,
    )
    db.add(item)
    db.flush()
    db.add(
        AuditEvent(
            actor_id=who[0].id,
            action="user_created",
            entity_id=item.id,
            details={"role": item.role, "direction_ids": sorted(ids)},
        )
    )
    db.commit()
    return service.user_json(item)


@app.post("/api/users/{user_id}")
def update_user(user_id: str, data: schemas.UserUpdate, db: DB, who: Identity):
    admin(who[0])
    staff.lock_admin_access(db, who[0].id)
    # Row lock: two administrators editing the same employee are applied one after another.
    item = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if not item:
        raise HTTPException(404, "Сотрудник не найден")
    staff.update(db, who[0], item, data)
    db.commit()
    return service.user_json(item)


@app.post("/api/users/{user_id}/password")
def reset_password(user_id: str, data: schemas.PasswordReset, db: DB, who: Identity):
    admin(who[0])
    item = db.get(User, user_id)
    if not item:
        raise HTTPException(404, "Сотрудник не найден")
    if item.id == who[0].id:
        raise HTTPException(422, "Свой пароль меняйте в профиле")
    staff.set_password(db, who[0], item, data.password)
    db.commit()
    return {"ok": True}


@app.post("/api/auth/password")
def change_password(data: schemas.PasswordChange, request: Request, db: DB, who: Identity):
    user, session = who
    # Same throttling as sign-in: a stolen session must not allow guessing the password.
    login_limit(user.username, request.client.host if request.client else "unknown")
    try:
        valid = passwords.verify(data.current_password, user.password_hash)
    except UnknownHashError:
        valid = False
    if not valid:
        raise HTTPException(422, "Текущий пароль указан неверно")
    staff.set_password(db, user, user, data.new_password, keep_session=session)
    db.commit()
    return {"ok": True}


@app.post("/api/users/{user_id}/active")
def activate(user_id: str, data: schemas.UserActive, db: DB, who: Identity):
    admin(who[0])
    staff.lock_admin_access(db, who[0].id)
    item = db.get(User, user_id)
    if not item:
        raise HTTPException(404, "Сотрудник не найден")
    if item.id == who[0].id and not data.active:
        raise HTTPException(422, "Нельзя отключить собственную учётную запись")
    item.active = data.active
    if not data.active:
        db.execute(delete(AuthSession).where(AuthSession.user_id == item.id))
    db.add(
        AuditEvent(
            actor_id=who[0].id,
            action="user_active_changed",
            entity_id=item.id,
            details={"active": data.active},
        )
    )
    db.commit()
    return service.user_json(item)


@app.get("/api/tasks")
def tasks(
    db: DB,
    who: Identity,
    q: str = Query("", max_length=200),
    status: schemas.Status | None = None,
    direction_id: str | None = None,
    mine: bool = False,
    review: bool = False,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
):
    user = who[0]
    query = select(Task).where(service.visibility(user))
    if q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(
            or_(
                Task.title.ilike(f"%{escaped}%", escape="\\"),
                Task.location.ilike(f"%{escaped}%", escape="\\"),
            )
        )
    if status:
        query = query.where(Task.status == status)
    if direction_id:
        query = query.where(Task.direction_id == direction_id)
    if mine:
        query = query.where(Task.assignee_id == user.id)
    if review:
        query = query.where(Task.reviewer_id == user.id, Task.status == "awaiting_review")
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.order_by(Task.updated_at.desc(), Task.id.desc()).offset((page - 1) * limit).limit(limit)
    ).all()
    closes = outbox.latest_close(db, {t.external_ticket_id for t in rows if t.external_ticket_id})
    items = []
    for t in rows:
        item = service.task_json(t, user)
        close = closes.get(t.external_ticket_id)
        item["external_close_status"] = close["status"] if close else None
        items.append(item)
    return {"items": items, "total": total, "page": page, "limit": limit}


@app.post("/api/tasks", status_code=201)
def create_task(data: schemas.TaskCreate, db: DB, who: Identity):
    user = who[0]
    service.direction(db, data.direction_id)
    assets.check_for_task(db, data.asset_id, data.direction_id)
    item = Task(**data.model_dump(), created_by=user.id)
    service.require_manager(user, item)
    if item.responsible_senior_id:
        service.member(db, item.responsible_senior_id, item.direction_id, {"senior"})
    db.add(item)
    service.record(db, user, item, "created", {"direction_id": item.direction_id})
    # Emergencies call the on-duty employee right away, in the same transaction as the task.
    if item.kind == "emergency" and settings().duty_auto_call:
        calls.start(db, item, user.id)
    db.commit()
    return service.task_json(item, user)


@app.get("/api/tasks/{task_id}")
def task(task_id: int, db: DB, who: Identity):
    item = service.get_task(db, who[0], task_id)
    result = service.task_json(item, who[0])
    result["external_ticket"] = None
    result["external_close"] = None
    if item.external_ticket_id:
        config = ZnunySettings()
        ticket = db.get(ExternalTicket, item.external_ticket_id)
        result["external_ticket"] = {
            **imports.ticket_json(ticket),
            "agent_url": config.ticket_link(ticket.external_id),
        }
        blocker = outbox.close_blocker(db, who[0], item, config)
        result["external_close"] = {
            "command": outbox.latest_close(db, [ticket.id]).get(ticket.id),
            # Only managers act on the ticket; others just see the delivery state.
            "blocker": blocker if service.manager(who[0], item) else None,
        }
    result["telegram"] = telegram_card(db, who[0], item)
    checklist = db.scalar(select(ChecklistInstance).where(ChecklistInstance.task_id == item.id))
    result["checklist"] = maintenance.checklist_json(checklist, item, who[0])
    asset = db.get(Asset, item.asset_id) if item.asset_id else None
    result["asset"] = {"id": asset.id, "name": asset.name, "status": asset.status} if asset else None
    chain = db.scalars(select(DutyCall).where(DutyCall.task_id == item.id).order_by(DutyCall.id))
    result["calls"] = [calls.call_json(c, who[0]) for c in chain]
    result["can_call"] = (
        service.manager(who[0], item)
        and item.status in calls.OPEN_TASK
        and not any(c["status"] == "calling" for c in result["calls"])
    )
    events = db.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id))
    result["events"] = [
        {
            "id": e.id,
            "actor_id": e.actor_id,
            "action": e.action,
            "details": e.details,
            "created_at": e.created_at,
        }
        for e in events
    ]
    return result


@app.post("/api/tasks/{task_id}/assign")
def assign(task_id: int, data: schemas.Assign, db: DB, who: Identity):
    item = service.get_task(db, who[0], task_id)
    service.assign(db, who[0], item, data)
    db.commit()
    return service.task_json(item, who[0])


@app.post("/api/tasks/{task_id}/transfer")
def transfer(task_id: int, data: schemas.Transfer, db: DB, who: Identity):
    item = service.get_task(db, who[0], task_id)
    service.transfer(db, who[0], item, data)
    db.commit()
    return service.task_json(item, who[0])


@app.post("/api/tasks/{task_id}/status")
def transition(task_id: int, data: schemas.Transition, db: DB, who: Identity):
    item = service.get_task(db, who[0], task_id)
    service.transition(db, who[0], item, data)
    db.commit()
    return service.task_json(item, who[0])


@app.exception_handler(IntegrationError)
async def integration_error(request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


def dispatcher(user):
    if user.role not in {"admin", "senior"}:
        raise HTTPException(403, "Входящая очередь доступна старшим инженерам")


@app.get("/api/integrations/znuny")
def znuny_status(db: DB, who: Identity):
    dispatcher(who[0])
    config = ZnunySettings()
    issue = ""
    try:
        config.validate_connection()
    except ImportFailure as exc:
        issue = str(exc)
    state = db.get(SyncState, config.instance)
    if state and state.fingerprint != config.fingerprint():
        issue = "Параметры источника изменились; требуется новый ZNUNY_INSTANCE"
    run = db.scalar(select(SyncRun).where(SyncRun.instance == config.instance).order_by(SyncRun.id.desc()))
    refused = db.scalar(
        select(func.count())
        .select_from(ExternalTicket)
        .where(ExternalTicket.instance == config.instance, ExternalTicket.unavailable_since.is_not(None))
    )
    return {
        "enabled": config.enabled,
        "ready": not issue,
        "issue": issue,
        "auto_sync": config.auto_sync,
        "instance": config.instance,
        "cursor": state.cursor if state else None,
        "run": imports.run_json(run),
        # Known tickets Znuny currently refuses + refused new IDs awaiting a re-check.
        "unavailable": refused + (len(state.retry_ids) if state else 0),
    }


@app.post("/api/integrations/znuny/sync", status_code=202)
def request_znuny_sync(db: DB, who: Identity):
    admin(who[0])
    run = imports.enqueue(db, ZnunySettings(), who[0].id)
    db.commit()
    return imports.run_json(run)


@app.get("/api/external-tickets")
def external_tickets(
    db: DB,
    who: Identity,
    q: str = Query("", max_length=200),
    unassigned: bool = True,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
):
    dispatcher(who[0])
    linked = (
        select(Task.id)
        .where(Task.external_ticket_id == ExternalTicket.id, Task.external_primary.is_(True))
        .scalar_subquery()
    )
    unfinished = (
        select(Task.id)
        .where(Task.external_ticket_id == ExternalTicket.id, Task.status.not_in(routing.FINISHED_TASK))
        .exists()
    )
    query = select(ExternalTicket, linked.label("task_id"))
    if unassigned:
        # Waiting for a first task, or reopened in Znuny after all tasks were finished.
        query = query.where(or_(linked.is_(None), and_(ExternalTicket.reopened_at.is_not(None), ~unfinished)))
    if q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(
            or_(
                ExternalTicket.title.ilike(f"%{escaped}%", escape="\\"),
                ExternalTicket.number.ilike(f"%{escaped}%", escape="\\"),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(ExternalTicket.synced_at.desc(), ExternalTicket.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    )
    router = routing.Router(db)
    return {
        "items": [
            {
                **{k: v for k, v in imports.ticket_json(t).items() if k != "description"},
                "task_id": task_id,
                "route": None if task_id else router.resolve(t).json(),
            }
            for t, task_id in rows
        ],
        "total": total,
    }


@app.get("/api/external-tickets/{ticket_id}")
def external_ticket(ticket_id: int, db: DB, who: Identity):
    dispatcher(who[0])
    ticket = db.get(ExternalTicket, ticket_id)
    if not ticket:
        raise HTTPException(404, "Обращение не найдено")
    task_id = routing.primary_task(db, ticket_id)
    route = None if task_id else routing.Router(db).resolve(ticket).json()
    tasks = db.execute(
        select(Task.id, Task.status, Task.external_primary)
        .where(Task.external_ticket_id == ticket_id)
        .order_by(Task.id)
    )
    return {
        **imports.ticket_json(ticket),
        "task_id": task_id,
        "route": route,
        "tasks": [{"id": i, "status": status, "primary": primary} for i, status, primary in tasks],
        "can_dispatch": routing.needs_dispatch(db, ticket),
    }


@app.post("/api/external-tickets/{ticket_id}/dispatch", status_code=201)
def dispatch_ticket(ticket_id: int, data: schemas.TicketDispatch, db: DB, who: Identity):
    dispatcher(who[0])
    ticket = db.scalar(select(ExternalTicket).where(ExternalTicket.id == ticket_id).with_for_update())
    if not ticket:
        raise HTTPException(404, "Обращение не найдено")
    if not routing.needs_dispatch(db, ticket):
        raise HTTPException(409, "По обращению уже создана задача; откройте её карточку")
    service.direction(db, data.direction_id)
    service.member(db, data.responsible_senior_id, data.direction_id, {"senior"})
    # After a reopen the finished primary task and its reports stay as they are.
    reopened = ticket.reopened_at is not None
    item = routing.create_primary_task(
        db,
        ticket,
        data.direction_id,
        data.responsible_senior_id,
        who[0].id,
        {"reason": data.reason, "reopened": reopened},
        primary=not reopened,
    )
    ticket.reopened_at = None
    db.commit()
    return service.task_json(item, who[0])


def rule_json(rule):
    keys = [
        "id",
        "queue",
        "service",
        "direction_id",
        "responsible_senior_id",
        "active",
        "version",
        "updated_at",
    ]
    return {key: getattr(rule, key) for key in keys}


def save_rule(db, rule, data, actor, action):
    if not data.queue and not data.service:
        raise HTTPException(422, "Укажите очередь или услугу Znuny")
    service.direction(db, data.direction_id)
    active = getattr(data, "active", True)
    if active:
        service.member(db, data.responsible_senior_id, data.direction_id, {"senior"})
        duplicate = select(RoutingRule.id).where(
            RoutingRule.active.is_(True), RoutingRule.queue == data.queue, RoutingRule.service == data.service
        )
        if rule.id:
            duplicate = duplicate.where(RoutingRule.id != rule.id)
        if db.scalar(duplicate):
            raise HTTPException(409, "Активное правило для этой очереди и услуги уже есть")
    for key in ["queue", "service", "direction_id", "responsible_senior_id"]:
        setattr(rule, key, getattr(data, key))
    rule.active = active
    db.add(rule)
    db.flush()
    # Saving an active rule routes the matching open tickets that are still waiting.
    routed = routing.apply_rules(db) if active else 0
    db.add(
        AuditEvent(
            actor_id=actor.id,
            action=action,
            entity_id=str(rule.id),
            details={
                "queue": rule.queue,
                "service": rule.service,
                "direction_id": rule.direction_id,
                "responsible_senior_id": rule.responsible_senior_id,
                "active": rule.active,
                "routed": routed,
            },
        )
    )
    db.commit()
    return {"rule": rule_json(rule), "routed": routed}


@app.get("/api/routing-rules")
def routing_rules(db: DB, who: Identity):
    admin(who[0])
    rules = db.scalars(
        select(RoutingRule).order_by(RoutingRule.active.desc(), RoutingRule.queue, RoutingRule.service)
    )

    def known(column):
        # Exact names seen in imported tickets help avoid typos in rules.
        return list(db.scalars(select(column).where(column != "").distinct().order_by(column).limit(500)))

    return {
        "items": [rule_json(rule) for rule in rules],
        "queues": known(ExternalTicket.queue),
        "services": known(ExternalTicket.service),
    }


@app.post("/api/routing-rules", status_code=201)
def create_routing_rule(data: schemas.RoutingRuleCreate, db: DB, who: Identity):
    admin(who[0])
    return save_rule(db, RoutingRule(created_by=who[0].id), data, who[0], "routing_rule_created")


@app.post("/api/routing-rules/{rule_id}")
def update_routing_rule(rule_id: int, data: schemas.RoutingRuleUpdate, db: DB, who: Identity):
    admin(who[0])
    rule = db.get(RoutingRule, rule_id)
    if not rule:
        raise HTTPException(404, "Правило не найдено")
    if rule.version != data.version:
        raise HTTPException(409, "Правило уже изменили. Обновите страницу")
    return save_rule(db, rule, data, who[0], "routing_rule_updated")


@app.post("/api/tasks/{task_id}/close-external", status_code=201)
def close_external(task_id: int, db: DB, who: Identity):
    item = service.get_task(db, who[0], task_id)
    command = outbox.request_close(db, who[0], item, ZnunySettings())
    db.commit()
    return outbox.command_json(command)


@app.get("/api/integration-commands")
def integration_commands(
    db: DB,
    who: Identity,
    attention: bool = False,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
):
    admin(who[0])
    query = select(IntegrationCommand)
    if attention:
        query = query.where(IntegrationCommand.status.in_(["failed", "unknown"]))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.order_by(IntegrationCommand.updated_at.desc(), IntegrationCommand.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    )
    return {"items": [outbox.command_json(c) for c in rows], "total": total}


@app.get("/api/integration-commands/{command_id}")
def integration_command(command_id: int, db: DB, who: Identity):
    command = db.get(IntegrationCommand, command_id)
    if not command:
        raise HTTPException(404, "Команда не найдена")
    outbox.require_owner(db, who[0], command)
    attempts = db.scalars(
        select(IntegrationAttempt)
        .where(IntegrationAttempt.command_id == command_id)
        .order_by(IntegrationAttempt.id)
    ).all()
    return outbox.command_json(command, attempts)


@app.post("/api/integration-commands/{command_id}/retry")
def retry_command(command_id: int, db: DB, who: Identity):
    command = outbox.retry(db, who[0], command_id, ZnunySettings())
    db.commit()
    return outbox.command_json(command)


@app.post("/api/integration-commands/{command_id}/cancel")
def cancel_command(command_id: int, db: DB, who: Identity):
    command = outbox.cancel(db, who[0], command_id)
    db.commit()
    return outbox.command_json(command)


def telegram_card(db, user, task):
    messages = db.scalars(
        select(IntegrationCommand)
        .where(IntegrationCommand.task_id == task.id, IntegrationCommand.kind == "telegram_message")
        .order_by(IntegrationCommand.id.desc())
        .limit(20)
    )
    card = {"messages": [outbox.command_json(c) for c in messages], "recipients": None, "issue": None}
    if service.manager(user, task):
        issue = ""
        try:
            TelegramSettings().check()
        except IntegrationError as exc:
            issue = str(exc)
        people = [task.assignee_id, task.reviewer_id, task.responsible_senior_id]
        ids = list(dict.fromkeys(uid for uid in people if uid))
        linked = set(db.scalars(select(TelegramLink.user_id).where(TelegramLink.user_id.in_(ids))))
        card["recipients"] = [{"id": uid, "linked": uid in linked} for uid in ids]
        card["issue"] = issue
    return card


@app.post("/api/tasks/{task_id}/notify", status_code=201)
def notify(task_id: int, data: schemas.TelegramNotify, db: DB, who: Identity):
    item = service.get_task(db, who[0], task_id)
    command = telegram.request_notify(db, who[0], item, data.recipient_id, TelegramSettings())
    db.commit()
    return outbox.command_json(command)


@app.get("/api/telegram")
def telegram_me(db: DB, who: Identity):
    config = TelegramSettings()
    issue = ""
    try:
        config.check()
    except IntegrationError as exc:
        issue = str(exc)
    link = db.get(TelegramLink, who[0].id)
    return {
        "ready": not issue,
        # Configuration details are for the administrator only.
        "issue": issue if who[0].role == "admin" or not issue else "Telegram не настроен на сервере",
        "bot_username": config.bot_username or None,
        "linked": link is not None,
        "linked_at": link.linked_at if link else None,
    }


@app.post("/api/telegram/code", status_code=201)
def telegram_code(db: DB, who: Identity):
    config = TelegramSettings()
    config.check()
    code, expires_at = telegram.new_code(db, who[0])
    db.commit()
    return {"code": code, "expires_at": expires_at, "deep_link": config.deep_link(code)}


@app.post("/api/telegram/unlink")
def telegram_unlink(db: DB, who: Identity):
    removed = db.execute(delete(TelegramLink).where(TelegramLink.user_id == who[0].id)).rowcount
    if removed:
        db.add(AuditEvent(actor_id=who[0].id, action="telegram_unlinked", entity_id=who[0].id, details={}))
    db.commit()
    return {"linked": False}


@app.get("/api/telegram/status")
def telegram_status(db: DB, who: Identity):
    admin(who[0])
    config = TelegramSettings()
    issue = ""
    try:
        config.check()
    except IntegrationError as exc:
        issue = str(exc)
    current = db.get(TelegramState, 1)
    return {
        "ready": not issue,
        "issue": issue,
        "bot_username": config.bot_username or None,
        "seen_at": current.seen_at if current else None,
        "error": current.error if current else "",
        "linked": db.scalar(select(func.count()).select_from(TelegramLink)),
    }


@app.get("/api/duty")
def duty_overview(db: DB, who: Identity, start: date | None = None, days: int = Query(7, ge=1, le=31)):
    start = start or datetime.now(duty.zone()).date()
    return duty.overview(db, who[0], start, days)


@app.post("/api/duty/shifts", status_code=201)
def create_shift(data: schemas.ShiftCreate, db: DB, who: Identity):
    shift = duty.create(db, who[0], data)
    db.commit()
    return duty.shift_json(shift, who[0])


@app.post("/api/duty/shifts/{shift_id}/cancel")
def cancel_shift(shift_id: int, data: schemas.ShiftCancel, db: DB, who: Identity):
    shift = duty.visible_shift(db, who[0], shift_id, lock=True)
    duty.cancel(db, who[0], shift, data)
    db.commit()
    return duty.shift_json(shift, who[0])


@app.post("/api/duty/shifts/{shift_id}/check-in")
def check_in(shift_id: int, db: DB, who: Identity):
    shift = duty.visible_shift(db, who[0], shift_id, lock=True)
    duty.check_in(db, who[0], shift)
    db.commit()
    return duty.shift_json(shift, who[0])


@app.post("/api/duty/shifts/{shift_id}/handover", status_code=201)
def request_handover(shift_id: int, data: schemas.ShiftHandover, db: DB, who: Identity):
    shift = duty.visible_shift(db, who[0], shift_id, lock=True)
    handover = duty.request_handover(db, who[0], shift, data)
    db.commit()
    return {"id": handover.id, "status": handover.status}


@app.post("/api/duty/shifts/{shift_id}/force")
def force_shift(shift_id: int, data: schemas.ShiftHandover, db: DB, who: Identity):
    shift = duty.visible_shift(db, who[0], shift_id, lock=True)
    target = duty.force(db, who[0], shift, data)
    db.commit()
    return duty.shift_json(target, who[0])


@app.post("/api/duty/handovers/{handover_id}/{action}")
def decide_handover(handover_id: int, action: Literal["accept", "decline", "cancel"], db: DB, who: Identity):
    handover = duty.decide(db, who[0], handover_id, action)
    db.commit()
    return {"id": handover.id, "status": handover.status}


@app.get("/api/duty/events")
def duty_events(db: DB, who: Identity, direction_id: str):
    if not duty.can_see(who[0], direction_id):
        raise HTTPException(404, "Направление не найдено")
    rows = db.scalars(
        select(DutyEvent)
        .where(DutyEvent.direction_id == direction_id)
        .order_by(DutyEvent.id.desc())
        .limit(100)
    )
    return [
        {
            "id": e.id,
            "shift_id": e.shift_id,
            "actor_id": e.actor_id,
            "action": e.action,
            "details": e.details,
            "created_at": e.created_at,
        }
        for e in rows
    ]


@app.post("/api/tasks/{task_id}/call-duty", status_code=201)
def call_duty(task_id: int, db: DB, who: Identity):
    item = service.get_task(db, who[0], task_id)
    call = calls.request(db, who[0], item)
    db.commit()
    return calls.call_json(call, who[0]) if call else None


@app.post("/api/duty/calls/{call_id}/accept")
def accept_call(call_id: int, db: DB, who: Identity):
    call, _ = calls.accept(db, who[0], call_id)
    db.commit()
    return calls.call_json(call, who[0])


@app.post("/api/duty/calls/{call_id}/cancel")
def cancel_call(call_id: int, db: DB, who: Identity):
    call = calls.cancel(db, who[0], call_id)
    db.commit()
    return calls.call_json(call, who[0])


@app.get("/api/duty/calls/mine")
def my_calls(db: DB, who: Identity):
    rows = db.execute(
        select(DutyCall, Task.title)
        .join(Task, Task.id == DutyCall.task_id)
        .where(DutyCall.user_id == who[0].id, DutyCall.status == "calling")
        .order_by(DutyCall.deadline)
    )
    return [{**calls.call_json(c, who[0]), "task_id": c.task_id, "title": title} for c, title in rows]


@app.get("/api/assets")
def list_assets(
    db: DB,
    who: Identity,
    q: str = Query("", max_length=200),
    direction_id: str | None = None,
    kind: str | None = None,
    decommissioned: bool = False,
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
):
    parent = aliased(Asset)
    query = (
        select(Asset, parent.name)
        .outerjoin(parent, parent.id == Asset.parent_id)
        .where(assets.visible(who[0]))
    )
    if not decommissioned:
        query = query.where(Asset.status == "active")
    if direction_id:
        query = query.where(Asset.direction_id == direction_id)
    if kind:
        query = query.where(Asset.kind == kind)
    if q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(
            or_(
                Asset.name.ilike(f"%{escaped}%", escape="\\"),
                Asset.inventory_number.ilike(f"%{escaped}%", escape="\\"),
                Asset.location.ilike(f"%{escaped}%", escape="\\"),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(Asset.name, Asset.id).offset((page - 1) * limit).limit(limit))
    return {"items": [assets.asset_json(a, who[0], parent_name) for a, parent_name in rows], "total": total}


@app.get("/api/assets/{asset_id}")
def asset_detail(asset_id: int, db: DB, who: Identity):
    user = who[0]
    asset = assets.get(db, user, asset_id)
    parent = db.get(Asset, asset.parent_id) if asset.parent_id else None
    children = db.scalars(
        select(Asset).where(Asset.parent_id == asset.id, assets.visible(user)).order_by(Asset.name)
    )
    # Incident and repair history: linked tasks the user may see.
    history = db.scalars(
        select(Task)
        .where(Task.asset_id == asset.id, service.visibility(user))
        .order_by(Task.created_at.desc())
        .limit(100)
    )
    return {
        **assets.asset_json(asset, user, parent.name if parent else None),
        "children": [assets.asset_json(c, user, asset.name) for c in children],
        "tasks": [
            {"id": t.id, "title": t.title, "kind": t.kind, "status": t.status, "created_at": t.created_at}
            for t in history
        ],
    }


@app.post("/api/assets", status_code=201)
def create_asset(data: schemas.AssetCreate, db: DB, who: Identity):
    asset = assets.save(db, who[0], Asset(created_by=who[0].id), data, "asset_created")
    db.commit()
    return assets.asset_json(asset, who[0])


@app.post("/api/assets/{asset_id}")
def update_asset(asset_id: int, data: schemas.AssetUpdate, db: DB, who: Identity):
    asset = assets.get(db, who[0], asset_id, lock=True)
    service.check_version(asset, data.version)
    assets.save(db, who[0], asset, data, "asset_updated")
    db.commit()
    return assets.asset_json(asset, who[0])


def documents_page(db, user, query, page, limit):
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(Document.title, Document.id).offset((page - 1) * limit).limit(limit)
    ).all()
    ids = [doc.id for doc, _ in rows]
    latest = {}
    if ids:
        for version in db.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id.in_(ids))
            .order_by(DocumentVersion.document_id, DocumentVersion.number.desc())
            .distinct(DocumentVersion.document_id)
        ):
            latest[version.document_id] = version
    return {
        "items": [documents.document_json(doc, scope, user, latest.get(doc.id)) for doc, scope in rows],
        "total": total,
    }


@app.get("/api/documents")
def list_documents(
    db: DB,
    who: Identity,
    q: str = Query("", max_length=200),
    category: str | None = None,
    asset_id: int | None = None,
    direction_id: str | None = None,
    archived: bool = False,
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
):
    query, asset = documents.listing(who[0])
    query = query.where(Document.archived.is_(archived))
    if category:
        query = query.where(Document.category == category)
    if asset_id is not None:
        query = query.where(Document.asset_id == asset_id)
    if direction_id:
        query = query.where(func.coalesce(Document.direction_id, asset.direction_id) == direction_id)
    if q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(Document.title.ilike(f"%{escaped}%", escape="\\"))
    return documents_page(db, who[0], query, page, limit)


@app.get("/api/documents/{document_id}")
def document_detail(document_id: int, db: DB, who: Identity):
    document, scope = documents.get(db, who[0], document_id)
    versions = db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.number.desc())
    ).all()
    result = documents.document_json(document, scope, who[0], versions[0] if versions else None)
    result["versions"] = [documents.version_json(v) for v in versions]
    return result


def uploader(user):
    # Cheap early refusal before reading a large body; the full check runs with the scope.
    if user.role not in {"admin", "senior"}:
        raise HTTPException(403, "Документы добавляет старший направления или администратор")


@app.post("/api/documents", status_code=201)
async def upload_document(
    request: Request,
    who: Identity,
    title: str = Query(min_length=2, max_length=250),
    category: str = Query(),
    asset_id: int | None = None,
    direction_id: str | None = None,
    note: str = Query("", max_length=500),
):
    uploader(who[0])
    if category not in documents.CATEGORIES:
        raise HTTPException(422, "Неизвестная категория документа")
    filename = documents.clean_name(request.headers.get("x-file-name"))
    upload = await documents.receive(request, filename)
    meta = {"title": title.strip(), "category": category, "asset_id": asset_id, "direction_id": direction_id}
    document_id = await run_in_threadpool(documents.store, who[0].id, upload, filename, note, None, meta)
    return {"id": document_id}


@app.post("/api/documents/{document_id}/versions", status_code=201)
async def upload_version(
    document_id: int, request: Request, who: Identity, note: str = Query("", max_length=500)
):
    uploader(who[0])
    filename = documents.clean_name(request.headers.get("x-file-name"))
    upload = await documents.receive(request, filename)
    await run_in_threadpool(documents.store, who[0].id, upload, filename, note, document_id)
    return {"id": document_id}


@app.post("/api/documents/{document_id}/archive")
def archive_document(document_id: int, data: schemas.DocumentArchive, db: DB, who: Identity):
    document, scope = documents.get(db, who[0], document_id, lock=True)
    if not documents.can_manage(who[0], scope):
        raise HTTPException(403, "Архивировать документ может старший направления или администратор")
    document.archived = data.archived
    db.add(
        AuditEvent(
            actor_id=who[0].id,
            action="document_archived" if data.archived else "document_restored",
            entity_id=str(document.id),
            details={},
        )
    )
    db.commit()
    return documents.document_json(document, scope, who[0])


@app.get("/api/documents/{document_id}/versions/{version_id}/file")
def download_version(document_id: int, version_id: int, db: DB, who: Identity):
    document, _ = documents.get(db, who[0], document_id)
    version = db.get(DocumentVersion, version_id)
    if not version or version.document_id != document.id:
        raise HTTPException(404, "Версия не найдена")
    path = documents.file_path(version)
    if not path.is_file():
        raise HTTPException(410, "Файл отсутствует в хранилище; восстановите его из резервной копии")
    return FileResponse(
        path,
        media_type=version.content_type,
        filename=version.filename,
        # Never rendered in the cabinet's origin: always a download, no scripts even if opened.
        headers={"Content-Security-Policy": "sandbox"},
    )


@app.post("/api/tasks/{task_id}/checklist")
def update_checklist(task_id: int, data: schemas.ChecklistUpdate, db: DB, who: Identity):
    item = service.get_task(db, who[0], task_id)
    checklist = maintenance.update_checklist(db, who[0], item, data)
    db.commit()
    return maintenance.checklist_json(checklist, item, who[0])


def planning_scope(user):
    if user.role in {"admin", "senior"}:
        return True
    return MaintenancePlan.direction_id.in_(service.directions(user))


@app.get("/api/checklists")
def checklist_templates(db: DB, who: Identity):
    user = who[0]
    query = select(ChecklistTemplate).order_by(ChecklistTemplate.name)
    if user.role not in {"admin", "senior"}:
        query = query.where(ChecklistTemplate.direction_id.in_(service.directions(user)))
    result = []
    for template in db.scalars(query):
        version = maintenance.latest_version(db, template.id)
        result.append(
            {
                "id": template.id,
                "name": template.name,
                "direction_id": template.direction_id,
                "version": version.number if version else None,
                "items": version.items if version else [],
                "can_manage": maintenance.can_manage(user, template.direction_id),
            }
        )
    return result


@app.post("/api/checklists", status_code=201)
def create_checklist(data: schemas.ChecklistTemplateCreate, db: DB, who: Identity):
    template = maintenance.create_template(db, who[0], data)
    db.commit()
    return {"id": template.id}


@app.post("/api/checklists/{template_id}/versions", status_code=201)
def add_checklist_version(
    template_id: int, data: schemas.ChecklistTemplateVersionCreate, db: DB, who: Identity
):
    template = db.scalar(
        select(ChecklistTemplate).where(ChecklistTemplate.id == template_id).with_for_update()
    )
    if not template:
        raise HTTPException(404, "Шаблон не найден")
    version = maintenance.add_version(db, who[0], template, data.items)
    db.commit()
    return {"id": template.id, "version": version.number}


@app.get("/api/maintenance/plans")
def maintenance_plans(db: DB, who: Identity):
    plans = db.scalars(select(MaintenancePlan).where(planning_scope(who[0])).order_by(MaintenancePlan.title))
    return [maintenance.plan_json(db, plan, who[0]) for plan in plans]


def visible_plan(db, user, plan_id, lock=False):
    query = select(MaintenancePlan).where(MaintenancePlan.id == plan_id, planning_scope(user))
    plan = db.scalar(query.with_for_update() if lock else query)
    if not plan:
        raise HTTPException(404, "План не найден")
    return plan


@app.get("/api/maintenance/plans/{plan_id}")
def maintenance_plan(plan_id: int, db: DB, who: Identity):
    plan = visible_plan(db, who[0], plan_id)
    runs = db.scalars(
        select(MaintenanceRun)
        .where(MaintenanceRun.plan_id == plan.id)
        .order_by(MaintenanceRun.period.desc())
        .limit(60)
    )
    return {
        **maintenance.plan_json(db, plan, who[0]),
        "runs": [
            {"id": r.id, "period": r.period, "status": r.status, "task_id": r.task_id, "reason": r.reason}
            for r in runs
        ],
    }


@app.post("/api/maintenance/plans", status_code=201)
def create_plan(data: schemas.PlanSave, db: DB, who: Identity):
    plan = maintenance.save_plan(db, who[0], MaintenancePlan(created_by=who[0].id), data)
    db.add(AuditEvent(actor_id=who[0].id, action="plan_created", entity_id=str(plan.id), details={}))
    db.commit()
    return maintenance.plan_json(db, plan, who[0])


@app.post("/api/maintenance/plans/{plan_id}")
def update_plan(plan_id: int, data: schemas.PlanUpdate, db: DB, who: Identity):
    plan = visible_plan(db, who[0], plan_id, lock=True)
    service.check_version(plan, data.version)
    maintenance.save_plan(db, who[0], plan, data)
    db.add(AuditEvent(actor_id=who[0].id, action="plan_updated", entity_id=str(plan.id), details={}))
    db.commit()
    return maintenance.plan_json(db, plan, who[0])


@app.post("/api/maintenance/plans/{plan_id}/pause")
def pause_plan(plan_id: int, data: schemas.PlanPause, db: DB, who: Identity):
    plan = visible_plan(db, who[0], plan_id, lock=True)
    maintenance.set_paused(db, who[0], plan, data.paused)
    db.add(
        AuditEvent(
            actor_id=who[0].id,
            action="plan_paused" if data.paused else "plan_resumed",
            entity_id=str(plan.id),
            details={},
        )
    )
    db.commit()
    return maintenance.plan_json(db, plan, who[0])


@app.post("/api/maintenance/generate")
def generate_maintenance(who: Identity):
    admin(who[0])
    return {"created": maintenance.generate_due()}
