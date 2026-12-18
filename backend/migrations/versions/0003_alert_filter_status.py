"""Distinguish emitted alerts from filtered signal events."""
from alembic import op
import sqlalchemy as sa

revision = "0003_alert_filter_status"
down_revision = "0002_symbol_cooldowns"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "alerts",
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
    )
    op.add_column("alerts", sa.Column("reason_code", sa.Text(), nullable=True))
    with op.batch_alter_table("alerts") as batch:
        batch.create_check_constraint(
            "ck_alerts_status",
            "status IN ('active', 'filtered')",
        )


def downgrade():
    with op.batch_alter_table("alerts") as batch:
        batch.drop_constraint("ck_alerts_status", type_="check")
        batch.drop_column("reason_code")
        batch.drop_column("status")
