"""duty_shifts"""

import sqlalchemy as sa
from alembic import op

revision = "2fcb8a3c1859"
down_revision = "668fae3c7aec"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "duty_shifts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("direction_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("checked_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("kind IN ('primary','backup')", name="shift_kind"),
        sa.CheckConstraint("status IN ('scheduled','cancelled')", name="shift_status"),
        sa.CheckConstraint("ends_at > starts_at", name="shift_positive"),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["direction_id"],
            ["directions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_shifts_direction_time", "duty_shifts", ["direction_id", "starts_at", "ends_at"], unique=False
    )
    op.create_index("ix_shifts_user_time", "duty_shifts", ["user_id", "starts_at"], unique=False)
    op.create_table(
        "duty_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("direction_id", sa.String(length=36), nullable=False),
        sa.Column("shift_id", sa.Integer(), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["direction_id"],
            ["directions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["shift_id"],
            ["duty_shifts.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_duty_events_direction_id"), "duty_events", ["direction_id"], unique=False)
    op.create_table(
        "duty_handovers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("shift_id", sa.Integer(), nullable=False),
        sa.Column("from_user_id", sa.String(length=36), nullable=False),
        sa.Column("to_user_id", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_by", sa.String(length=36), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('pending','accepted','declined','cancelled')", name="handover_status"),
        sa.ForeignKeyConstraint(
            ["from_user_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["shift_id"],
            ["duty_shifts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["to_user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_duty_handovers_shift_id"), "duty_handovers", ["shift_id"], unique=False)
    op.create_index(op.f("ix_duty_handovers_to_user_id"), "duty_handovers", ["to_user_id"], unique=False)
    op.create_index(
        "uq_handover_pending",
        "duty_handovers",
        ["shift_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade():
    op.drop_index(
        "uq_handover_pending", table_name="duty_handovers", postgresql_where=sa.text("status = 'pending'")
    )
    op.drop_index(op.f("ix_duty_handovers_to_user_id"), table_name="duty_handovers")
    op.drop_index(op.f("ix_duty_handovers_shift_id"), table_name="duty_handovers")
    op.drop_table("duty_handovers")
    op.drop_index(op.f("ix_duty_events_direction_id"), table_name="duty_events")
    op.drop_table("duty_events")
    op.drop_index("ix_shifts_user_time", table_name="duty_shifts")
    op.drop_index("ix_shifts_direction_time", table_name="duty_shifts")
    op.drop_table("duty_shifts")
