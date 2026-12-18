"""Create alert and paper-trade schema.

Revision ID: 0001_initial
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("details", sa.Text(), nullable=False),
    )
    op.create_index("ix_alerts_created_at", "alerts", ["created_at"])
    op.create_table(
        "paper_trades",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("side", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="open"),
        sa.CheckConstraint("side IN ('long','short')", name="ck_paper_trades_side"),
        sa.CheckConstraint("quantity > 0", name="ck_paper_trades_quantity"),
        sa.CheckConstraint("entry_price > 0", name="ck_paper_trades_entry_price"),
    )
    op.create_index("ix_paper_trades_created_at", "paper_trades", ["created_at"])


def downgrade():
    op.drop_index("ix_paper_trades_created_at", table_name="paper_trades")
    op.drop_table("paper_trades")
    op.drop_index("ix_alerts_created_at", table_name="alerts")
    op.drop_table("alerts")
