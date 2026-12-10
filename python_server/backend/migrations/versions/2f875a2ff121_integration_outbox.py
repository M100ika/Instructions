"""integration_outbox"""

import sqlalchemy as sa
from alembic import op

revision = "2f875a2ff121"
down_revision = "30e62d8c5636"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "integration_commands",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("external_ticket_id", sa.Integer(), nullable=True),
        sa.Column("recipient_id", sa.String(length=36), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('znuny_close','telegram_message')", name="command_kind"),
        sa.CheckConstraint(
            "status IN ('pending','sending','unknown','succeeded','failed','cancelled')",
            name="command_status",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["external_ticket_id"],
            ["external_tickets.id"],
        ),
        sa.ForeignKeyConstraint(
            ["recipient_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_commands_due", "integration_commands", ["status", "next_attempt_at"], unique=False)
    op.create_index(
        op.f("ix_integration_commands_task_id"), "integration_commands", ["task_id"], unique=False
    )
    op.create_index(
        "uq_commands_active_close",
        "integration_commands",
        ["external_ticket_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'znuny_close' AND status IN ('pending','sending','unknown')"),
    )
    op.create_table(
        "integration_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("command_id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["command_id"],
            ["integration_commands.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_integration_attempts_command_id"), "integration_attempts", ["command_id"], unique=False
    )


def downgrade():
    active = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM integration_commands WHERE status IN ('pending','sending','unknown')")
    )
    if active:
        raise RuntimeError("Есть неотправленные внешние команды; откат схемы потеряет их")
    op.drop_index(op.f("ix_integration_attempts_command_id"), table_name="integration_attempts")
    op.drop_table("integration_attempts")
    op.drop_index(
        "uq_commands_active_close",
        table_name="integration_commands",
        postgresql_where=sa.text("kind = 'znuny_close' AND status IN ('pending','sending','unknown')"),
    )
    op.drop_index(op.f("ix_integration_commands_task_id"), table_name="integration_commands")
    op.drop_index("ix_commands_due", table_name="integration_commands")
    op.drop_table("integration_commands")
