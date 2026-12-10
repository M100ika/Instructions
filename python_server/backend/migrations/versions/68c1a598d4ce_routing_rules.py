"""routing_rules"""

import sqlalchemy as sa
from alembic import op

revision = "68c1a598d4ce"
down_revision = "6f6d94d084af"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "routing_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("queue", sa.String(length=250), nullable=False),
        sa.Column("service", sa.String(length=250), nullable=False),
        sa.Column("direction_id", sa.String(length=36), nullable=False),
        sa.Column("responsible_senior_id", sa.String(length=36), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("queue <> '' OR service <> ''", name="routing_rule_key"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["direction_id"], ["directions.id"]),
        sa.ForeignKeyConstraint(["responsible_senior_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_routing_rules_active",
        "routing_rules",
        ["queue", "service"],
        unique=True,
        postgresql_where=sa.text("active = true"),
    )
    op.add_column(
        "external_tickets", sa.Column("state_type", sa.String(length=100), server_default="", nullable=False)
    )
    # NULL author means the task/event was created by a routing rule.
    op.alter_column("task_events", "actor_id", existing_type=sa.VARCHAR(length=36), nullable=True)
    op.alter_column("tasks", "created_by", existing_type=sa.VARCHAR(length=36), nullable=True)


def downgrade():
    automatic = op.get_bind().scalar(
        sa.text(
            "SELECT (SELECT count(*) FROM tasks WHERE created_by IS NULL)"
            " + (SELECT count(*) FROM task_events WHERE actor_id IS NULL)"
        )
    )
    if automatic:
        raise RuntimeError(
            "Есть задачи, созданные правилами маршрутизации; откат схемы потеряет их авторство"
        )
    op.alter_column("tasks", "created_by", existing_type=sa.VARCHAR(length=36), nullable=False)
    op.alter_column("task_events", "actor_id", existing_type=sa.VARCHAR(length=36), nullable=False)
    op.drop_column("external_tickets", "state_type")
    op.drop_index(
        "uq_routing_rules_active", table_name="routing_rules", postgresql_where=sa.text("active = true")
    )
    op.drop_table("routing_rules")
