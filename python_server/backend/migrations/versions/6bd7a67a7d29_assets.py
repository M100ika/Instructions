"""assets"""

import sqlalchemy as sa
from alembic import op

revision = "6bd7a67a7d29"
down_revision = "5829e74bf314"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=250), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("direction_id", sa.String(length=36), nullable=True),
        sa.Column("inventory_number", sa.String(length=100), server_default="", nullable=False),
        sa.Column("location", sa.String(length=250), server_default="", nullable=False),
        sa.Column("responsible_id", sa.String(length=36), nullable=True),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("kind IN ('location','lab','system','equipment')", name="asset_kind"),
        sa.CheckConstraint("status IN ('active','decommissioned')", name="asset_status"),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name="asset_not_own_parent"),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["direction_id"],
            ["directions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["assets.id"],
        ),
        sa.ForeignKeyConstraint(
            ["responsible_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assets_direction", "assets", ["direction_id", "status"], unique=False)
    op.create_index(op.f("ix_assets_parent_id"), "assets", ["parent_id"], unique=False)
    op.create_index(
        "uq_assets_inventory",
        "assets",
        ["inventory_number"],
        unique=True,
        postgresql_where=sa.text("inventory_number <> ''"),
    )
    op.add_column("tasks", sa.Column("asset_id", sa.Integer(), nullable=True))
    op.create_index(op.f("ix_tasks_asset_id"), "tasks", ["asset_id"], unique=False)
    op.create_foreign_key("tasks_asset_id_fkey", "tasks", "assets", ["asset_id"], ["id"])


def downgrade():
    # WARNING: constraint name is None; this directive will fail as
    # rendered.  Add a name, or use a naming convention; see
    # https://alembic.sqlalchemy.org/en/latest/naming.html
    op.drop_constraint("tasks_asset_id_fkey", "tasks", type_="foreignkey")
    op.drop_index(op.f("ix_tasks_asset_id"), table_name="tasks")
    op.drop_column("tasks", "asset_id")
    op.drop_index(
        "uq_assets_inventory", table_name="assets", postgresql_where=sa.text("inventory_number <> ''")
    )
    op.drop_index(op.f("ix_assets_parent_id"), table_name="assets")
    op.drop_index("ix_assets_direction", table_name="assets")
    op.drop_table("assets")
