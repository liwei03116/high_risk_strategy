"""Add venue-aware paper-position exit monitoring state."""
from alembic import op
import sqlalchemy as sa

revision = "0004_position_exit_monitoring"
down_revision = "0003_alert_filter_status"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("paper_trades", sa.Column("venue", sa.Text(), nullable=True))
    op.add_column("paper_trades", sa.Column("best_price", sa.Float(), nullable=True))
    op.add_column("paper_trades", sa.Column("best_price_at", sa.Text(), nullable=True))
    op.add_column(
        "paper_trades",
        sa.Column("max_quote_volume", sa.Float(), nullable=False, server_default="0"),
    )
    op.add_column("paper_trades", sa.Column("partial_tp_alerted_at", sa.Text(), nullable=True))
    op.add_column("alerts", sa.Column("trade_id", sa.Integer(), nullable=True))
    with op.batch_alter_table("alerts") as batch:
        batch.create_foreign_key(
            "fk_alerts_paper_trade_id",
            "paper_trades",
            ["trade_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_alerts_trade_id_created_at", "alerts", ["trade_id", "created_at"])

    op.create_table(
        "position_market_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trade_id", sa.Integer(), nullable=False),
        sa.Column("observed_at", sa.Text(), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("open_interest", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["trade_id"], ["paper_trades.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_position_snapshots_trade_time",
        "position_market_snapshots",
        ["trade_id", "observed_at"],
    )

    op.execute(
        "UPDATE paper_trades SET best_price=entry_price, best_price_at=created_at WHERE best_price IS NULL"
    )


def downgrade():
    op.drop_index("ix_position_snapshots_trade_time", table_name="position_market_snapshots")
    op.drop_table("position_market_snapshots")
    op.drop_index("ix_alerts_trade_id_created_at", table_name="alerts")
    with op.batch_alter_table("alerts") as batch:
        batch.drop_constraint("fk_alerts_paper_trade_id", type_="foreignkey")
        batch.drop_column("trade_id")
    op.drop_column("paper_trades", "partial_tp_alerted_at")
    op.drop_column("paper_trades", "max_quote_volume")
    op.drop_column("paper_trades", "best_price_at")
    op.drop_column("paper_trades", "best_price")
    op.drop_column("paper_trades", "venue")
