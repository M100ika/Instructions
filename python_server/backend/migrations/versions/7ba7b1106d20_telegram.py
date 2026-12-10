"""telegram"""

import sqlalchemy as sa
from alembic import op

revision = "7ba7b1106d20"
down_revision = "2f875a2ff121"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "telegram_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("update_offset", sa.BigInteger(), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "telegram_link_codes",
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("code_hash"),
    )
    op.create_index(op.f("ix_telegram_link_codes_user_id"), "telegram_link_codes", ["user_id"], unique=False)
    op.create_table(
        "telegram_links",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
        sa.UniqueConstraint("chat_id"),
    )
    op.create_index(
        "uq_commands_active_message",
        "integration_commands",
        ["task_id", "recipient_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'telegram_message' AND status IN ('pending','sending','unknown')"),
    )


def downgrade():
    op.drop_index(
        "uq_commands_active_message",
        table_name="integration_commands",
        postgresql_where=sa.text("kind = 'telegram_message' AND status IN ('pending','sending','unknown')"),
    )
    op.drop_table("telegram_links")
    op.drop_index(op.f("ix_telegram_link_codes_user_id"), table_name="telegram_link_codes")
    op.drop_table("telegram_link_codes")
    op.drop_table("telegram_state")
