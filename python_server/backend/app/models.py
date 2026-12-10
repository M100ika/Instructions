from datetime import UTC, date, datetime
from typing import ClassVar
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now():
    return datetime.now(UTC)


def uid():
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class Direction(Base):
    __tablename__ = "directions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(120), unique=True)


class Membership(Base):
    __tablename__ = "memberships"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    direction_id: Mapped[str] = mapped_column(ForeignKey("directions.id"), primary_key=True)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin','senior','engineer','technician','lab')", name="user_role"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    full_name: Mapped[str] = mapped_column(String(150))
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    directions: Mapped[list[Direction]] = relationship(secondary="memberships", lazy="selectin")


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf: Mapped[str] = mapped_column(String(100))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('new','assigned','in_progress','awaiting_review','rework','completed','rejected')",
            name="task_status",
        ),
        CheckConstraint("kind IN ('repair','emergency','maintenance','routine')", name="task_kind"),
        CheckConstraint(
            "reviewer_id IS NULL OR assignee_id IS NULL OR reviewer_id <> assignee_id", name="no_self_review"
        ),
        Index(
            "uq_tasks_external_primary",
            "external_ticket_id",
            unique=True,
            postgresql_where=text("external_primary = true"),
        ),
        Index("ix_tasks_direction_status", "direction_id", "status"),
        Index("ix_tasks_assignee_status", "assignee_id", "status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(250))
    description: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    kind: Mapped[str] = mapped_column(String(20), default="repair")
    status: Mapped[str] = mapped_column(String(24), default="new")
    direction_id: Mapped[str | None] = mapped_column(ForeignKey("directions.id"))
    responsible_senior_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    requires_review: Mapped[bool] = mapped_column(Boolean, default=False)
    report: Mapped[str] = mapped_column(Text, default="")
    external_ticket_id: Mapped[int | None] = mapped_column(ForeignKey("external_tickets.id"), index=True)
    external_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL: created by a routing rule, not by a person.
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, onupdate=now, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version}


class TaskEvent(Base):
    __tablename__ = "task_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(36))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ExternalTicket(Base):
    __tablename__ = "external_tickets"
    __table_args__ = (UniqueConstraint("instance", "external_id", name="uq_external_source"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instance: Mapped[str] = mapped_column(String(40))
    external_id: Mapped[str] = mapped_column(String(100))
    number: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(250))
    description: Mapped[str] = mapped_column(Text)
    description_truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    queue: Mapped[str] = mapped_column(String(250))
    service: Mapped[str] = mapped_column(String(250))
    customer: Mapped[str] = mapped_column(String(250))
    state: Mapped[str] = mapped_column(String(100))
    state_type: Mapped[str] = mapped_column(String(100), default="", server_default="")
    source_created: Mapped[str] = mapped_column(String(100))
    source_changed: Mapped[str] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(String(200))
    asset: Mapped[str] = mapped_column(String(200))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    # Set while Znuny refuses this ticket; local data and work are kept and it is re-read every cycle.
    unavailable_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unavailable_reason: Mapped[str] = mapped_column(String(100), default="", server_default="")
    # Reopened in Znuny after all local work was finished; cleared by a new task or a new close.
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RoutingRule(Base):
    __tablename__ = "routing_rules"
    __table_args__ = (
        CheckConstraint("queue <> '' OR service <> ''", name="routing_rule_key"),
        Index(
            "uq_routing_rules_active",
            "queue",
            "service",
            unique=True,
            postgresql_where=text("active = true"),
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Empty value matches any queue/service. Names are compared exactly as Znuny returns them.
    queue: Mapped[str] = mapped_column(String(250), default="")
    service: Mapped[str] = mapped_column(String(250), default="")
    direction_id: Mapped[str] = mapped_column(ForeignKey("directions.id"))
    responsible_senior_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version}


class Asset(Base):
    """Registry of premises, labs, systems and equipment. Tasks linked to it form its history."""

    __tablename__ = "assets"
    __table_args__ = (
        CheckConstraint("kind IN ('location','lab','system','equipment')", name="asset_kind"),
        CheckConstraint("status IN ('active','decommissioned')", name="asset_status"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="asset_not_own_parent"),
        # Inventory numbers are unique when present; premises usually have none.
        Index(
            "uq_assets_inventory",
            "inventory_number",
            unique=True,
            postgresql_where=text("inventory_number <> ''"),
        ),
        Index("ix_assets_direction", "direction_id", "status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(250))
    kind: Mapped[str] = mapped_column(String(20))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), index=True)
    direction_id: Mapped[str | None] = mapped_column(ForeignKey("directions.id"))
    inventory_number: Mapped[str] = mapped_column(String(100), default="", server_default="")
    location: Mapped[str] = mapped_column(String(250), default="", server_default="")
    responsible_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version}


class Document(Base):
    """Knowledge base entry: schematics, instructions, regulations, error codes, photos."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "category IN ('schematic','instruction','regulation','error_codes','photo','other')",
            name="document_category",
        ),
        Index("ix_documents_scope", "direction_id", "asset_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(250))
    category: Mapped[str] = mapped_column(String(20))
    # Scope: an asset (its direction applies), a direction, or neither (visible to everyone).
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"))
    direction_id: Mapped[str | None] = mapped_column(ForeignKey("directions.id"))
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DocumentVersion(Base):
    """Immutable uploaded file. Stored outside the web root under a random key."""

    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "number", name="uq_document_version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(250))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(80), unique=True)
    note: Mapped[str] = mapped_column(String(500), default="")
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ChecklistTemplate(Base):
    __tablename__ = "checklist_templates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(250))
    direction_id: Mapped[str] = mapped_column(ForeignKey("directions.id"), index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ChecklistTemplateVersion(Base):
    """Immutable list of items. Editing a template adds a version; issued checklists keep theirs."""

    __tablename__ = "checklist_template_versions"
    __table_args__ = (UniqueConstraint("template_id", "number", name="uq_checklist_version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("checklist_templates.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    # [{"text": str, "required": bool}]
    items: Mapped[list] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ChecklistInstance(Base):
    """Checklist issued with a task: a snapshot of the template version and the results."""

    __tablename__ = "checklist_instances"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), unique=True)
    template_version_id: Mapped[int | None] = mapped_column(ForeignKey("checklist_template_versions.id"))
    items: Mapped[list] = mapped_column(JSON)
    # [{"done": bool, "note": str}] aligned with items.
    results: Mapped[list] = mapped_column(JSON)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version}


class MaintenancePlan(Base):
    __tablename__ = "maintenance_plans"
    __table_args__ = (
        CheckConstraint("frequency IN ('daily','weekly','monthly')", name="plan_frequency"),
        CheckConstraint("weekday IS NULL OR weekday BETWEEN 0 AND 6", name="plan_weekday"),
        CheckConstraint("month_day IS NULL OR month_day BETWEEN 1 AND 31", name="plan_month_day"),
        CheckConstraint("assignee_mode IN ('fixed','on_duty','senior')", name="plan_assignee_mode"),
        CheckConstraint("missed_policy IN ('latest','all')", name="plan_missed_policy"),
        CheckConstraint("due_hours BETWEEN 1 AND 744", name="plan_due_hours"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(250))
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    direction_id: Mapped[str] = mapped_column(ForeignKey("directions.id"), index=True)
    frequency: Mapped[str] = mapped_column(String(10))
    weekday: Mapped[int | None] = mapped_column(Integer)
    # 29-31 in a shorter month means its last day.
    month_day: Mapped[int | None] = mapped_column(Integer)
    # Local wall-clock start of each period in settings().duty_timezone.
    start_time: Mapped[str] = mapped_column(String(5))
    starts_on: Mapped[date] = mapped_column(Date)
    due_hours: Mapped[int] = mapped_column(Integer, default=24)
    assignee_mode: Mapped[str] = mapped_column(String(10), default="senior")
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    responsible_senior_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    template_id: Mapped[int | None] = mapped_column(ForeignKey("checklist_templates.id"))
    missed_policy: Mapped[str] = mapped_column(String(10), default="latest")
    paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Last local date that was processed (generated or skipped); nothing at or before it is revisited.
    last_period: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version}


class MaintenanceRun(Base):
    """One period of one plan: at most one row (and one task) per plan and period."""

    __tablename__ = "maintenance_runs"
    __table_args__ = (
        UniqueConstraint("plan_id", "period", name="uq_maintenance_period"),
        CheckConstraint("status IN ('created','skipped')", name="run_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("maintenance_plans.id"), index=True)
    period: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    reason: Mapped[str] = mapped_column(String(250), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DutyShift(Base):
    """A duty interval of one employee in one direction. Times are UTC."""

    __tablename__ = "duty_shifts"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="shift_positive"),
        CheckConstraint("kind IN ('primary','backup')", name="shift_kind"),
        CheckConstraint("status IN ('scheduled','cancelled')", name="shift_status"),
        Index("ix_shifts_direction_time", "direction_id", "starts_at", "ends_at"),
        Index("ix_shifts_user_time", "user_id", "starts_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    direction_id: Mapped[str] = mapped_column(ForeignKey("directions.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(10), default="primary")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12), default="scheduled")
    # "On shift" is a check-in on an assigned shift, not a free-standing switch.
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version}


class DutyHandover(Base):
    """Handing (the rest of) a shift to a colleague; effective only after they accept."""

    __tablename__ = "duty_handovers"
    __table_args__ = (
        CheckConstraint("status IN ('pending','accepted','declined','cancelled')", name="handover_status"),
        Index("uq_handover_pending", "shift_id", unique=True, postgresql_where=text("status = 'pending'")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shift_id: Mapped[int] = mapped_column(ForeignKey("duty_shifts.id"), index=True)
    from_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    to_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # Moment the replacement takes over (the shift is split there).
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    requested_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DutyEvent(Base):
    __tablename__ = "duty_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    direction_id: Mapped[str] = mapped_column(ForeignKey("directions.id"), index=True)
    shift_id: Mapped[int | None] = mapped_column(ForeignKey("duty_shifts.id"))
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DutyCall(Base):
    """One step of an emergency call chain: who was called for a task, and what happened."""

    __tablename__ = "duty_calls"
    __table_args__ = (
        CheckConstraint("level IN (0, 1, 2)", name="call_level"),
        CheckConstraint("status IN ('calling','accepted','expired','cancelled')", name="call_status"),
        # One open call per task at a time.
        Index("uq_calls_active", "task_id", unique=True, postgresql_where=text("status = 'calling'")),
        Index("ix_calls_due", "status", "deadline"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    # 0 primary on-duty, 1 backup on-duty, 2 senior.
    level: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="calling")
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TelegramLink(Base):
    """A confirmed chat of an employee. Only the poller creates it, from a one-time code."""

    __tablename__ = "telegram_links"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TelegramLinkCode(Base):
    __tablename__ = "telegram_link_codes"
    # Only a hash is stored; the code itself is shown once to its owner.
    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TelegramState(Base):
    """Single row: getUpdates offset and poller heartbeat survive restarts."""

    __tablename__ = "telegram_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    update_offset: Mapped[int] = mapped_column(BigInteger, default=0)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str] = mapped_column(Text, default="")


ACTIVE_COMMAND = "status IN ('pending','sending','unknown')"


class IntegrationCommand(Base):
    """Outbox: an external call saved with the local change and executed after commit."""

    __tablename__ = "integration_commands"
    __table_args__ = (
        CheckConstraint("kind IN ('znuny_close','telegram_message')", name="command_kind"),
        CheckConstraint(
            "status IN ('pending','sending','unknown','succeeded','failed','cancelled')",
            name="command_status",
        ),
        # At most one close command in flight per ticket.
        Index(
            "uq_commands_active_close",
            "external_ticket_id",
            unique=True,
            postgresql_where=text(f"kind = 'znuny_close' AND {ACTIVE_COMMAND}"),
        ),
        # At most one message per task and recipient in flight or awaiting a decision.
        Index(
            "uq_commands_active_message",
            "task_id",
            "recipient_id",
            unique=True,
            postgresql_where=text(f"kind = 'telegram_message' AND {ACTIVE_COMMAND}"),
        ),
        Index("ix_commands_due", "status", "next_attempt_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"), index=True)
    external_ticket_id: Mapped[int | None] = mapped_column(ForeignKey("external_tickets.id"))
    recipient_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # Claims so far; the retry policy and backoff use it.
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # A 'sending' command whose lease expired was interrupted: its outcome is unknown.
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class IntegrationAttempt(Base):
    __tablename__ = "integration_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    command_id: Mapped[int] = mapped_column(ForeignKey("integration_commands.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # '' while in flight, then succeeded / retry / failed / unknown.
    outcome: Mapped[str] = mapped_column(String(20), default="")
    error: Mapped[str] = mapped_column(Text, default="")


class SyncState(Base):
    __tablename__ = "sync_states"
    instance: Mapped[str] = mapped_column(String(40), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    cursor: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # New TicketIDs that Znuny refused: not stored yet, so they are revisited by every cycle.
    retry_ids: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")


class SyncRun(Base):
    __tablename__ = "sync_runs"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','retry','succeeded','failed')", name="sync_status"),
        Index(
            "uq_sync_active",
            "instance",
            unique=True,
            postgresql_where=text("status IN ('queued','running','retry')"),
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instance: Mapped[str] = mapped_column(ForeignKey("sync_states.instance"))
    requested_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    range_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    range_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Resumable TicketSearch partitioning while pending_ids is not known yet.
    discovery: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    pending_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    # Consecutive failed passes without progress.
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # Consecutive tickets refused by Znuny; a long streak means an account/session problem.
    refused_streak: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
