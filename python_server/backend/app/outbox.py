"""Durable outbox of external commands. PostgreSQL is authoritative; Redis only wakes workers.

A command is saved in the same transaction as the local change, then claimed by a worker with
a lease, executed without an open database transaction and finished in a new one. Every claim
is journaled in integration_attempts. Delivery is at-least-once: only idempotent kinds retry an
unknown outcome automatically; the rest wait for a person's decision.
"""

from datetime import timedelta
from time import monotonic

from celery.exceptions import SoftTimeLimitExceeded
from fastapi import HTTPException
from sqlalchemy import select

from . import service
from .db import SessionLocal
from .errors import DeliveryUnknown, IntegrationError, TransientError
from .models import (
    ExternalTicket,
    IntegrationAttempt,
    IntegrationCommand,
    Task,
    TaskEvent,
    TelegramLink,
    User,
    now,
)
from .telegram import TelegramClient, TelegramSettings
from .znuny import ImportFailure, ZnunyClient, ZnunySettings

ACTIVE = ("pending", "sending", "unknown")
# Longer than the hard time limit of the outbox task, so a live worker never loses its lease.
LEASE = timedelta(seconds=360)
BACKOFF = [30, 120, 600, 1800, 3600]
MAX_ATTEMPTS = len(BACKOFF) + 1
# Idempotent kinds: an interrupted attempt is simply repeated (and verified) instead of 'unknown'.
IDEMPOTENT = {"znuny_close"}
OPEN_TASK = {"new", "assigned", "in_progress", "awaiting_review", "rework"}


def command_json(command, attempts=None):
    result = {
        key: getattr(command, key)
        for key in [
            "id",
            "kind",
            "status",
            "task_id",
            "external_ticket_id",
            "recipient_id",
            "attempts",
            "next_attempt_at",
            "last_error",
            "created_by",
            "created_at",
            "updated_at",
        ]
    }
    if attempts is not None:
        result["journal"] = [
            {
                "id": item.id,
                "started_at": item.started_at,
                "finished_at": item.finished_at,
                "outcome": item.outcome,
                "error": item.error,
            }
            for item in attempts
        ]
    return result


def latest_close(db, ticket_ids):
    """Most recent close command per ticket, for task cards and lists."""
    if not ticket_ids:
        return {}
    rows = db.scalars(
        select(IntegrationCommand)
        .where(
            IntegrationCommand.kind == "znuny_close", IntegrationCommand.external_ticket_id.in_(ticket_ids)
        )
        .order_by(IntegrationCommand.external_ticket_id, IntegrationCommand.id.desc())
        .distinct(IntegrationCommand.external_ticket_id)
    )
    return {row.external_ticket_id: command_json(row) for row in rows}


def close_blocker(db, user, task, config):
    """Why the linked ticket cannot be closed now; '' when it can."""
    if not task.external_ticket_id:
        return "Задача не связана с обращением Znuny"
    if not service.manager(user, task):
        return "Закрыть обращение может старший направления задачи или администратор"
    try:
        config.validate_write()
    except ImportFailure as exc:
        return str(exc)
    ticket = db.get(ExternalTicket, task.external_ticket_id)
    if ticket.instance != config.instance:
        return "Обращение относится к другому экземпляру Znuny"
    if ticket.state_type == "closed":
        return "Обращение уже закрыто в Znuny"
    statuses = db.scalars(select(Task.status).where(Task.external_ticket_id == ticket.id))
    if any(status in OPEN_TASK for status in statuses):
        return "Сначала завершите или отклоните все задачи по обращению"
    if db.scalar(
        select(IntegrationCommand.id).where(
            IntegrationCommand.kind == "znuny_close",
            IntegrationCommand.external_ticket_id == ticket.id,
            IntegrationCommand.status.in_(ACTIVE),
        )
    ):
        return "Закрытие уже ожидает отправки"
    return ""


def request_close(db, user, task, config):
    service.require_manager(user, task)
    if not task.external_ticket_id:
        raise HTTPException(409, "Задача не связана с обращением Znuny")
    # Lock the ticket: serializes with the importer, another close request and dispatch.
    db.scalar(select(ExternalTicket).where(ExternalTicket.id == task.external_ticket_id).with_for_update())
    blocker = close_blocker(db, user, task, config)
    if blocker:
        raise HTTPException(409, blocker)
    command = IntegrationCommand(
        kind="znuny_close",
        task_id=task.id,
        external_ticket_id=task.external_ticket_id,
        payload={"state": config.close_state},
        created_by=user.id,
    )
    db.add(command)
    db.flush()
    service.record(db, user, task, "external_close_requested", {"command_id": command.id})
    return command


def locked_command(db, command_id):
    command = db.scalar(
        select(IntegrationCommand).where(IntegrationCommand.id == command_id).with_for_update()
    )
    if not command:
        raise HTTPException(404, "Команда не найдена")
    return command


def require_owner(db, user, command):
    task = db.get(Task, command.task_id) if command.task_id else None
    if user.role != "admin" and not (task and service.manager(user, task)):
        raise HTTPException(403, "Действие доступно администратору или старшему направления задачи")
    return task


def retry(db, user, command_id, config):
    command = locked_command(db, command_id)
    task = require_owner(db, user, command)
    if command.status not in {"failed", "unknown"}:
        raise HTTPException(409, "Повторить можно только команду с ошибкой или неизвестным результатом")
    try:
        if command.kind == "znuny_close":
            config.validate_write()
        else:
            TelegramSettings().check()
    except IntegrationError as exc:
        raise HTTPException(409, str(exc)) from None
    command.status = "pending"
    command.attempts = 0
    command.next_attempt_at = now()
    command.last_error = ""
    if task:
        service.record(db, user, task, "external_command_retry", {"command_id": command.id})
    return command


def cancel(db, user, command_id):
    command = locked_command(db, command_id)
    task = require_owner(db, user, command)
    if command.status == "sending":
        raise HTTPException(409, "Команда отправляется; дождитесь результата")
    if command.status not in {"pending", "failed", "unknown"}:
        raise HTTPException(409, "Команда уже завершена")
    command.status = "cancelled"
    if task:
        service.record(db, user, task, "external_command_cancelled", {"command_id": command.id})
    return command


def system_event(db, task_id, action, details):
    if task_id:
        db.add(TaskEvent(task_id=task_id, actor_id=None, action=action, details=details))


def expire_leases():
    """A worker died or was killed mid-call. The outcome of that attempt is unknown."""
    with SessionLocal() as db:
        stale = db.scalars(
            select(IntegrationCommand)
            .where(IntegrationCommand.status == "sending", IntegrationCommand.lease_until < now())
            .with_for_update(skip_locked=True)
        ).all()
        for command in stale:
            for attempt in db.scalars(
                select(IntegrationAttempt).where(
                    IntegrationAttempt.command_id == command.id, IntegrationAttempt.finished_at.is_(None)
                )
            ):
                attempt.finished_at = now()
                attempt.outcome = "unknown"
                attempt.error = "Обработчик прерван; результат попытки неизвестен"
            conclude(db, command, "unknown", "Обработчик прерван; результат попытки неизвестен")
        db.commit()


def claim():
    with SessionLocal() as db:
        command = db.scalar(
            select(IntegrationCommand)
            .where(IntegrationCommand.status == "pending", IntegrationCommand.next_attempt_at <= now())
            .order_by(IntegrationCommand.next_attempt_at, IntegrationCommand.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if command is None:
            return None
        command.status = "sending"
        command.attempts += 1
        command.lease_until = now() + LEASE
        attempt = IntegrationAttempt(command_id=command.id)
        db.add(attempt)
        db.commit()
        return command.id, attempt.id


def conclude(db, command, outcome, error="", result=None, retry_after=None):
    """Apply an attempt outcome to the command; caller commits."""
    if outcome == "unknown" and command.kind in IDEMPOTENT:
        outcome = "retry"
    command.lease_until = None
    command.last_error = error
    if outcome == "succeeded":
        command.status = "succeeded"
        command.result = result
    elif outcome == "retry" and command.attempts < MAX_ATTEMPTS:
        command.status = "pending"
        delay = max(BACKOFF[command.attempts - 1], retry_after or 0)
        command.next_attempt_at = now() + timedelta(seconds=delay)
    elif outcome == "unknown":
        command.status = "unknown"
    else:
        command.status = "failed"
    if command.status in {"failed", "unknown"}:
        action = "external_command_failed" if command.status == "failed" else "external_command_unknown"
        system_event(db, command.task_id, action, {"command_id": command.id, "error": error})


class ZnunyClose:
    @staticmethod
    def prepare(db, command):
        ticket = db.get(ExternalTicket, command.external_ticket_id)
        return {"instance": ticket.instance, "external_id": ticket.external_id}

    @staticmethod
    def run(snapshot, clients):
        """Runs without a database session. Returns the verified ticket values."""
        config, factory = clients["znuny"]
        config.validate_write()
        if snapshot["instance"] != config.instance:
            raise ImportFailure("Обращение относится к другому экземпляру Znuny")
        client = factory(config)
        try:
            client.connect()
            values = client.close_ticket(snapshot["external_id"])
            if not client.is_closed(values):
                raise ImportFailure("Znuny принял запрос, но обращение не закрыто; проверьте статус закрытия")
            return values
        finally:
            client.close()

    @staticmethod
    def succeeded(db, command, values):
        ticket = db.scalar(
            select(ExternalTicket).where(ExternalTicket.id == command.external_ticket_id).with_for_update()
        )
        for name, value in values.items():
            setattr(ticket, name, value)
        ticket.synced_at = now()
        ticket.unavailable_since = None
        ticket.unavailable_reason = ""
        ticket.reopened_at = None
        system_event(
            db, command.task_id, "external_closed", {"command_id": command.id, "state": values["state"]}
        )
        return {"state": values["state"], "state_type": values["state_type"]}


class TelegramMessage:
    @staticmethod
    def prepare(db, command):
        # The chat is resolved at send time: an unlinked or disabled employee gets nothing.
        link = db.get(TelegramLink, command.recipient_id)
        user = db.get(User, command.recipient_id)
        chat_id = link.chat_id if link and user and user.active else None
        return {
            "chat_id": chat_id,
            "text": command.payload["text"],
            "reply_markup": command.payload.get("reply_markup"),
        }

    @staticmethod
    def run(snapshot, clients):
        if snapshot["chat_id"] is None:
            raise IntegrationError("Сотрудник отключил Telegram или его доступ отключён")
        config, factory = clients["telegram"]
        client = factory(config)
        try:
            message_id = client.send_message(snapshot["chat_id"], snapshot["text"], snapshot["reply_markup"])
            return {"message_id": message_id}
        finally:
            client.close()

    @staticmethod
    def succeeded(db, command, values):
        system_event(
            db,
            command.task_id,
            "telegram_delivered",
            {"command_id": command.id, "recipient_id": command.recipient_id},
        )
        return values


HANDLERS = {"znuny_close": ZnunyClose, "telegram_message": TelegramMessage}


def execute(command_id, attempt_id, config, client_factory, telegram=None):
    clients = {
        "znuny": (config, client_factory),
        "telegram": telegram or (TelegramSettings(), TelegramClient),
    }
    with SessionLocal() as db:
        command = db.get(IntegrationCommand, command_id)
        handler = HANDLERS[command.kind]
        snapshot = handler.prepare(db, command)
    values, error, retry_after = None, "", None
    try:
        values = handler.run(snapshot, clients)
        outcome = "succeeded"
    except TransientError as exc:
        outcome, error, retry_after = "retry", str(exc), exc.retry_after
    except DeliveryUnknown as exc:
        outcome, error = "unknown", str(exc)
    except IntegrationError as exc:
        outcome, error = "failed", str(exc)
    except SoftTimeLimitExceeded:
        outcome, error = "unknown", "Превышено время обработки; результат неизвестен"
    except Exception:  # noqa: BLE001 -- a bug must not be retried blindly; message stays generic
        outcome, error = "failed", "Внутренняя ошибка обработки; требуется проверка администратором"
    with SessionLocal() as db:
        command = db.scalar(
            select(IntegrationCommand).where(IntegrationCommand.id == command_id).with_for_update()
        )
        attempt = db.get(IntegrationAttempt, attempt_id)
        attempt.finished_at = now()
        attempt.outcome = outcome
        attempt.error = error
        if command.status != "sending":
            # Lease expired and the command was re-evaluated meanwhile; keep the journal only.
            db.commit()
            return
        result = handler.succeeded(db, command, values) if outcome == "succeeded" else None
        conclude(db, command, outcome, error, result, retry_after)
        db.commit()


def process_outbox(config=None, client_factory=ZnunyClient, budget=45, telegram=None):
    config = config or ZnunySettings()
    deadline = monotonic() + budget
    expire_leases()
    while monotonic() < deadline:
        claimed = claim()
        if claimed is None:
            return
        execute(*claimed, config, client_factory, telegram)
