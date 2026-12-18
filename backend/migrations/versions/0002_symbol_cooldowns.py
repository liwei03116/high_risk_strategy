"""Persist 48-hour symbol cooldowns."""
from alembic import op
import sqlalchemy as sa

revision = "0002_symbol_cooldowns"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "symbol_cooldowns",
        sa.Column("symbol", sa.Text(), primary_key=True),
        sa.Column("detected_at", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
    )
    op.create_index("ix_symbol_cooldowns_expires_at", "symbol_cooldowns", ["expires_at"])


def downgrade():
    op.drop_index("ix_symbol_cooldowns_expires_at", table_name="symbol_cooldowns")
    op.drop_table("symbol_cooldowns")
