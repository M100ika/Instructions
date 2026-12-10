"""duty_calls"""

import sqlalchemy as sa
from alembic import op

revision = "5829e74bf314"
down_revision = "2fcb8a3c1859"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "duty_calls",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('calling','accepted','expired','cancelled')", name="call_status"),
        sa.CheckConstraint("level IN (0, 1, 2)", name="call_level"),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_calls_due", "duty_calls", ["status", "deadline"], unique=False)
    op.create_index(op.f("ix_duty_calls_task_id"), "duty_calls", ["task_id"], unique=False)
    op.create_index(op.f("ix_duty_calls_user_id"), "duty_calls", ["user_id"], unique=False)
    op.create_index(
        "uq_calls_active",
        "duty_calls",
        ["task_id"],
        unique=True,
        postgresql_where=sa.text("status = 'calling'"),
    )


def downgrade():
    op.drop_index("uq_calls_active", table_name="duty_calls", postgresql_where=sa.text("status = 'calling'"))
    op.drop_index(op.f("ix_duty_calls_user_id"), table_name="duty_calls")
    op.drop_index(op.f("ix_duty_calls_task_id"), table_name="duty_calls")
    op.drop_index("ix_calls_due", table_name="duty_calls")
    op.drop_table("duty_calls")
