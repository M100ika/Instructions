"""import_resilience"""

import sqlalchemy as sa
from alembic import op

revision = "30e62d8c5636"
down_revision = "68c1a598d4ce"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "external_tickets", sa.Column("unavailable_since", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "external_tickets",
        sa.Column("unavailable_reason", sa.String(length=100), server_default="", nullable=False),
    )
    op.add_column("sync_runs", sa.Column("discovery", sa.JSON(), nullable=True))
    op.add_column("sync_runs", sa.Column("refused_streak", sa.Integer(), server_default="0", nullable=False))
    op.add_column("sync_states", sa.Column("retry_ids", sa.JSON(), server_default="[]", nullable=False))


def downgrade():
    # Refused new TicketIDs are forgotten; they return only if changed again in Znuny.
    op.drop_column("sync_states", "retry_ids")
    op.drop_column("sync_runs", "refused_streak")
    op.drop_column("sync_runs", "discovery")
    op.drop_column("external_tickets", "unavailable_reason")
    op.drop_column("external_tickets", "unavailable_since")
