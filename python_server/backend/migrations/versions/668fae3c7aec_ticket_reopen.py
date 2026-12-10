"""ticket_reopen"""

import sqlalchemy as sa
from alembic import op

revision = "668fae3c7aec"
down_revision = "7ba7b1106d20"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("external_tickets", sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("external_tickets", "reopened_at")
