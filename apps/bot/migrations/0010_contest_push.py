"""Scene-scoped daily contest delivery and durable attempt markers."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "bot_contest_push",
        sa.Column("scene", sa.String(), primary_key=True),
        sa.Column("owner_id", sa.String(32), sa.ForeignKey("bot_users.id"), nullable=False),
        sa.Column("identity_key", sa.String(), nullable=False),
        sa.Column("native_grant", sa.String(), nullable=True),
        sa.Column("target", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("revision", sa.String(32), nullable=False),
        sa.Column("last_day", sa.String(10), nullable=True),
        sa.Column("last_status", sa.String(16), nullable=True),
    )


def downgrade():
    op.drop_table("bot_contest_push")
