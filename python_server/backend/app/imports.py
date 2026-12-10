"""Durable read-import queue. PostgreSQL is authoritative; Redis only wakes workers."""

import hashlib
from datetime import UTC, datetime, timedelta
from time import monotonic

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from . import routing
from .db import SessionLocal, engine
from .models import AuditEvent, ExternalTicket, SyncRun, SyncState, now
from .znuny import ImportFailure, TicketUnavailable, ZnunyClient, ZnunySettings

UNAVAILABLE_IN_A_ROW = 10


def locked_ticket(db, config, ticket_id):
    # Row lock serializes with a manual dispatch or rule application for the same ticket.
    return db.scalar(
        select(ExternalTicket)
        .where(ExternalTicket.instance == config.instance, ExternalTicket.external_id == ticket_id)
        .with_for_update()
    )


def store(db, config, state, ticket_id, values):
    ticket = locked_ticket(db, config, ticket_id)
    previous = None
    if ticket is None:
        ticket = ExternalTicket(instance=config.instance, **values)
        db.add(ticket)
    else:
        previous = ticket.state_type
        for name, value in values.items():
            setattr(ticket, name, value)
    ticket.synced_at = now()
    ticket.unavailable_since = None
    ticket.unavailable_reason = ""
    if ticket_id in state.retry_ids:
        state.retry_ids = [item for item in state.retry_ids if item != ticket_id]
    db.flush()
    routing.track_state(db, ticket, previous)
    routing.auto_route(db, ticket)


def unavailable(db, config, state, ticket_id, code):
    """Keep local data and work; make the refusal visible and re-check it in every cycle."""
    ticket = locked_ticket(db, config, ticket_id)
    if ticket is None:
        if ticket_id not in state.retry_ids:
            state.retry_ids = sorted([*state.retry_ids, ticket_id], key=int)
        return
    ticket.unavailable_since = ticket.unavailable_since or now()
    ticket.unavailable_reason = code[:100]


def enqueue(db, config, actor_id=None):
    config.validate_connection()
    db.execute(
        insert(SyncState)
        .values(instance=config.instance, fingerprint=config.fingerprint())
        .on_conflict_do_nothing()
    )
    state = db.scalar(select(SyncState).where(SyncState.instance == config.instance).with_for_update())
    if state.fingerprint != config.fingerprint():
        raise ImportFailure("Параметры источника изменились: требуется новый идентификатор ZNUNY_INSTANCE")
    existing = db.scalar(
        select(SyncRun).where(
            SyncRun.instance == config.instance, SyncRun.status.in_(["queued", "running", "retry"])
        )
    )
    if existing:
        return existing
    start = state.cursor or datetime.fromisoformat(config.start_at).astimezone(UTC)
    end = now() - timedelta(seconds=5)
    if end <= start:
        raise ImportFailure("Новых интервалов пока нет; повторите позже")
    run = SyncRun(
        instance=config.instance,
        requested_by=actor_id,
        range_start=start - timedelta(seconds=2),
        range_end=end,
    )
    db.add(run)
    db.flush()
    if actor_id:
        db.add(
            AuditEvent(
                actor_id=actor_id,
                action="znuny_import_requested",
                entity_id=str(run.id),
                details={"instance": config.instance},
            )
        )
    return run


def run_json(run):
    if not run:
        return None
    return {
        "id": run.id,
        "status": run.status,
        "processed": run.processed,
        "total": len(run.pending_ids) if run.pending_ids is not None else None,
        "attempts": run.attempts,
        "error": run.error,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
        "range_end": run.range_end,
        "next_attempt_at": run.next_attempt_at,
    }


def ticket_json(ticket):
    keys = [
        "id",
        "instance",
        "external_id",
        "number",
        "title",
        "description",
        "description_truncated",
        "queue",
        "service",
        "customer",
        "state",
        "state_type",
        "source_created",
        "source_changed",
        "location",
        "asset",
        "synced_at",
        "unavailable_since",
        "unavailable_reason",
        "reopened_at",
    ]
    return {key: getattr(ticket, key) for key in keys}


def process_import(config=None, client_factory=ZnunyClient):
    config = config or ZnunySettings()
    if not config.enabled:
        return
    # Session-level advisory lock survives the commits of individual imported tickets.
    key = int.from_bytes(
        hashlib.sha256(("znuny:" + config.instance).encode()).digest()[:8], "big", signed=True
    )
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
        if not lock.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}):
            return
        try:
            _process(config, client_factory)
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})


def _process(config, client_factory):
    with SessionLocal() as db:
        run = db.scalar(
            select(SyncRun)
            .where(SyncRun.instance == config.instance, SyncRun.status.in_(["queued", "running", "retry"]))
            .order_by(SyncRun.id)
        )
        if run is None and config.auto_sync:
            previous = db.scalar(
                select(SyncRun).where(SyncRun.instance == config.instance).order_by(SyncRun.id.desc())
            )
            # Exhausted runs need an explicit admin retry; do not create an infinite retry loop.
            if previous and (
                previous.status == "failed"
                or now() - previous.updated_at < timedelta(seconds=config.interval_seconds)
            ):
                return
            try:
                run = enqueue(db, config)
                db.commit()
            except ImportFailure:
                db.rollback()
                return
        if run is None or run.next_attempt_at > now():
            return
        run_id = run.id
        client = None
        # Stop starting new HTTP calls well before the Celery soft time limit; the next tick resumes.
        deadline = monotonic() + config.pass_seconds
        try:
            config.validate_connection()
            state = db.get(SyncState, config.instance)
            if state.fingerprint != config.fingerprint():
                raise ImportFailure("Настройки источника изменились во время импорта")
            run.status = "running"
            run.error = ""
            db.commit()
            client = client_factory(config)
            client.connect()
            if run.pending_ids is None:
                ids, progress = client.discover(run.range_start, run.range_end, run.discovery, deadline)
                run.attempts = 0
                if ids is None:
                    run.discovery = progress
                    run.updated_at = now()
                    db.commit()
                    return
                # Revisit known IDs even if they left the configured queue, and refused new IDs.
                known = db.scalars(
                    select(ExternalTicket.external_id).where(ExternalTicket.instance == config.instance)
                )
                run.pending_ids = sorted(set(ids).union(known, state.retry_ids), key=int)
                run.discovery = None
                db.commit()
            for ticket_id in run.pending_ids[run.processed : run.processed + config.batch_size]:
                if monotonic() > deadline:
                    break
                try:
                    values = client.ticket(ticket_id)
                except TicketUnavailable as exc:
                    # The streak is persisted, so batch/pass boundaries do not reset the safeguard.
                    run.refused_streak += 1
                    if run.refused_streak >= UNAVAILABLE_IN_A_ROW:
                        raise ImportFailure(
                            f"Znuny отказал в {UNAVAILABLE_IN_A_ROW} обращениях подряд; "
                            "проверьте права учётной записи и сессию"
                        ) from None
                    unavailable(db, config, state, ticket_id, exc.code)
                else:
                    run.refused_streak = 0
                    store(db, config, state, ticket_id, values)
                run.processed += 1
                run.attempts = 0
                run.updated_at = now()
                # Ticket, routed task and progress are atomic. Existing local work is never overwritten.
                db.commit()
            if run.processed == len(run.pending_ids):
                state.cursor = run.range_end
                run.status = "succeeded"
                db.commit()
        except Exception as exc:  # noqa: BLE001 -- persist a safe error; no upstream exception text in logs
            db.rollback()
            run = db.get(SyncRun, run_id)
            run.attempts += 1
            run.error = (
                str(exc)
                if isinstance(exc, ImportFailure)
                else "Внутренняя ошибка импорта; требуется проверка администратором"
            )
            run.status = "failed" if run.attempts >= 3 else "retry"
            run.next_attempt_at = now() + timedelta(seconds=30 * 2**run.attempts)
            db.commit()
        finally:
            if client:
                client.close()
