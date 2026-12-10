import logging

from celery import Celery
from sqlalchemy import delete

from .config import settings
from .db import SessionLocal
from .models import AuthSession, now

# httpx logs request URLs at INFO: they carry the Znuny SessionID (TicketGet) and the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
celery = Celery("ets", broker=settings().redis_url)
celery.conf.update(
    timezone="UTC",
    task_ignore_result=True,
    # 'expires' drops ticks that waited in the queue while the worker was busy: no backlog storms.
    beat_schedule={
        "expire-sessions": {"task": "expire_sessions", "schedule": 3600},
        "znuny-import": {"task": "znuny_import", "schedule": 15, "options": {"expires": 15}},
        "outbox": {"task": "outbox", "schedule": 10, "options": {"expires": 10}},
        "duty-escalation": {"task": "duty_escalation", "schedule": 30, "options": {"expires": 30}},
        "maintenance": {"task": "maintenance", "schedule": 60, "options": {"expires": 60}},
    },
)


@celery.task(name="expire_sessions")
def expire_sessions():
    with SessionLocal() as db:
        db.execute(delete(AuthSession).where(AuthSession.expires_at < now()))
        db.commit()


@celery.task(name="znuny_import", soft_time_limit=240, time_limit=270)
def znuny_import():
    from .imports import process_import

    process_import()


# Budget 45 s + one command (connect, update, verify: up to ~3 x 61 s) stays below the soft limit;
# the hard limit stays below the outbox lease (360 s).
@celery.task(name="outbox", soft_time_limit=280, time_limit=300)
def outbox():
    from .outbox import process_outbox

    process_outbox()


@celery.task(name="duty_escalation", soft_time_limit=60, time_limit=90)
def duty_escalation():
    from .calls import escalate_due

    escalate_due()


@celery.task(name="maintenance", soft_time_limit=120, time_limit=150)
def maintenance():
    from .maintenance import generate_due

    generate_due()
