"""Routing of imported tickets: Znuny queue/service → direction → responsible senior.

Only one unambiguous active rule with an available senior routes an open ticket.
Everything else stays in the visible «Требует распределения» queue with a reason.
"""

from dataclasses import dataclass

from sqlalchemy import exists, select

from .models import ExternalTicket, RoutingRule, Task, TaskEvent, User, now

# Standard Znuny state types. Closed history is imported, but never becomes new work.
OPEN_STATE_TYPES = {"new", "open", "pending reminder", "pending auto"}
CLOSED_STATE_TYPES = {"closed", "merged", "removed"}
FINISHED_TASK = {"completed", "rejected"}

REASONS = {
    "no_rule": "Нет правила для этой очереди и услуги",
    "ambiguous": "Подходят правила с разными получателями",
    "senior_unavailable": "Старший из правила неактивен или не состоит в направлении",
    "not_open": "Обращение закрыто в Znuny или тип статуса не получен",
}


@dataclass(frozen=True)
class Route:
    status: str
    rule: RoutingRule | None = None

    def json(self):
        return {
            "status": self.status,
            "reason": REASONS.get(self.status, ""),
            "rule_id": self.rule.id if self.rule else None,
            "direction_id": self.rule.direction_id if self.rule else None,
            "responsible_senior_id": self.rule.responsible_senior_id if self.rule else None,
        }


def specificity(rule):
    return bool(rule.queue) + bool(rule.service)


class Router:
    """Snapshot of active rules and their seniors for one transaction."""

    def __init__(self, db):
        self.rules = list(db.scalars(select(RoutingRule).where(RoutingRule.active.is_(True))))
        ids = {rule.responsible_senior_id for rule in self.rules}
        self.seniors = {user.id: user for user in db.scalars(select(User).where(User.id.in_(ids)))}

    def resolve(self, ticket):
        matches = [
            rule
            for rule in self.rules
            if rule.active and rule.queue in ("", ticket.queue) and rule.service in ("", ticket.service)
        ]
        if not matches:
            return Route("no_rule")
        best = max(specificity(rule) for rule in matches)
        top = [rule for rule in matches if specificity(rule) == best]
        if len({(rule.direction_id, rule.responsible_senior_id) for rule in top}) > 1:
            return Route("ambiguous")
        rule = min(top, key=lambda item: item.id)
        senior = self.seniors.get(rule.responsible_senior_id)
        if (
            not senior
            or not senior.active
            or senior.role != "senior"
            or rule.direction_id not in {d.id for d in senior.directions}
        ):
            return Route("senior_unavailable", rule)
        if ticket.state_type not in OPEN_STATE_TYPES:
            return Route("not_open", rule)
        return Route("ready", rule)


def primary_task(db, ticket_id):
    return db.scalar(
        select(Task.id).where(Task.external_ticket_id == ticket_id, Task.external_primary.is_(True))
    )


def create_primary_task(db, ticket, direction_id, senior_id, actor_id, details, primary=True):
    item = Task(
        title=ticket.title or "Обращение Znuny " + ticket.external_id,
        description=ticket.description[:20000],
        location=ticket.location,
        direction_id=direction_id,
        responsible_senior_id=senior_id,
        created_by=actor_id,
        external_ticket_id=ticket.id,
        external_primary=primary,
    )
    db.add(item)
    db.flush()
    db.add(
        TaskEvent(
            task_id=item.id,
            actor_id=actor_id,
            action="created",
            details={"direction_id": direction_id, "external_ticket_id": ticket.id, **details},
        )
    )
    return item


def auto_route(db, ticket, router=None):
    """Caller holds the ticket row lock; the partial unique index remains the final guard."""
    if primary_task(db, ticket.id):
        return None
    route = (router or Router(db)).resolve(ticket)
    if route.status != "ready":
        return None
    rule = route.rule
    return create_primary_task(
        db,
        ticket,
        rule.direction_id,
        rule.responsible_senior_id,
        None,
        {"rule_id": rule.id, "rule_queue": rule.queue, "rule_service": rule.service},
    )


def apply_rules(db):
    """Route every waiting ticket. Rows locked by the import worker are routed by the worker."""
    db.flush()
    router = Router(db)
    linked = exists().where(Task.external_ticket_id == ExternalTicket.id, Task.external_primary.is_(True))
    tickets = db.scalars(
        select(ExternalTicket)
        .where(~linked, ExternalTicket.state_type.in_(OPEN_STATE_TYPES))
        .order_by(ExternalTicket.id)
        .with_for_update(skip_locked=True)
    ).all()
    return sum(1 for ticket in tickets if auto_route(db, ticket, router))


def phase(state_type):
    if state_type in OPEN_STATE_TYPES:
        return "open"
    return "closed" if state_type in CLOSED_STATE_TYPES else None


def track_state(db, ticket, previous_state_type):
    """Make Znuny-side reopen/close visible; local tasks, reports and history stay untouched."""
    before, after = phase(previous_state_type), phase(ticket.state_type)
    if not before or not after or before == after:
        return
    primary = db.scalar(
        select(Task).where(Task.external_ticket_id == ticket.id, Task.external_primary.is_(True))
    )
    if primary is None:
        return
    statuses = set(db.scalars(select(Task.status).where(Task.external_ticket_id == ticket.id)))
    finished = statuses <= FINISHED_TASK
    if after == "open":
        # Reopened after all work was finished: back to the inbox for a senior's decision.
        if finished:
            ticket.reopened_at = now()
        action = "external_reopened"
    else:
        ticket.reopened_at = None
        action = "external_closed_outside"
    db.add(
        TaskEvent(
            task_id=primary.id,
            actor_id=None,
            action=action,
            details={"state": ticket.state, "work_finished": finished},
        )
    )


def needs_dispatch(db, ticket):
    """No task yet, or reopened in Znuny after all tasks were finished."""
    if not primary_task(db, ticket.id):
        return True
    return ticket.reopened_at is not None and not db.scalar(
        select(Task.id).where(Task.external_ticket_id == ticket.id, Task.status.not_in(FINISHED_TASK))
    )
