"""maintenance"""

import sqlalchemy as sa
from alembic import op

revision = "8f1c4f6e5319"
down_revision = "04c8ee35383f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "checklist_templates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=250), nullable=False),
        sa.Column("direction_id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["direction_id"],
            ["directions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_checklist_templates_direction_id"), "checklist_templates", ["direction_id"], unique=False
    )
    op.create_table(
        "checklist_template_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("template_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["template_id"],
            ["checklist_templates.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("template_id", "number", name="uq_checklist_version"),
    )
    op.create_index(
        op.f("ix_checklist_template_versions_template_id"),
        "checklist_template_versions",
        ["template_id"],
        unique=False,
    )
    op.create_table(
        "maintenance_plans",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=250), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("direction_id", sa.String(length=36), nullable=False),
        sa.Column("frequency", sa.String(length=10), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=True),
        sa.Column("month_day", sa.Integer(), nullable=True),
        sa.Column("start_time", sa.String(length=5), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("due_hours", sa.Integer(), nullable=False),
        sa.Column("assignee_mode", sa.String(length=10), nullable=False),
        sa.Column("assignee_id", sa.String(length=36), nullable=True),
        sa.Column("reviewer_id", sa.String(length=36), nullable=True),
        sa.Column("responsible_senior_id", sa.String(length=36), nullable=False),
        sa.Column("template_id", sa.Integer(), nullable=True),
        sa.Column("missed_policy", sa.String(length=10), nullable=False),
        sa.Column("paused", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("last_period", sa.Date(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("assignee_mode IN ('fixed','on_duty','senior')", name="plan_assignee_mode"),
        sa.CheckConstraint("frequency IN ('daily','weekly','monthly')", name="plan_frequency"),
        sa.CheckConstraint("missed_policy IN ('latest','all')", name="plan_missed_policy"),
        sa.CheckConstraint("due_hours BETWEEN 1 AND 744", name="plan_due_hours"),
        sa.CheckConstraint("month_day IS NULL OR month_day BETWEEN 1 AND 31", name="plan_month_day"),
        sa.CheckConstraint("weekday IS NULL OR weekday BETWEEN 0 AND 6", name="plan_weekday"),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["assets.id"],
        ),
        sa.ForeignKeyConstraint(
            ["assignee_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["direction_id"],
            ["directions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["responsible_senior_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["template_id"],
            ["checklist_templates.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_maintenance_plans_asset_id"), "maintenance_plans", ["asset_id"], unique=False)
    op.create_index(
        op.f("ix_maintenance_plans_direction_id"), "maintenance_plans", ["direction_id"], unique=False
    )
    op.create_table(
        "checklist_instances",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("template_version_id", sa.Integer(), nullable=True),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.ForeignKeyConstraint(
            ["template_version_id"],
            ["checklist_template_versions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id"),
    )
    op.create_table(
        "maintenance_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(length=250), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('created','skipped')", name="run_status"),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["maintenance_plans.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "period", name="uq_maintenance_period"),
    )
    op.create_index(op.f("ix_maintenance_runs_plan_id"), "maintenance_runs", ["plan_id"], unique=False)
    op.add_column("tasks", sa.Column("due_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("tasks", "due_at")
    op.drop_index(op.f("ix_maintenance_runs_plan_id"), table_name="maintenance_runs")
    op.drop_table("maintenance_runs")
    op.drop_table("checklist_instances")
    op.drop_index(op.f("ix_maintenance_plans_direction_id"), table_name="maintenance_plans")
    op.drop_index(op.f("ix_maintenance_plans_asset_id"), table_name="maintenance_plans")
    op.drop_table("maintenance_plans")
    op.drop_index(
        op.f("ix_checklist_template_versions_template_id"), table_name="checklist_template_versions"
    )
    op.drop_table("checklist_template_versions")
    op.drop_index(op.f("ix_checklist_templates_direction_id"), table_name="checklist_templates")
    op.drop_table("checklist_templates")
