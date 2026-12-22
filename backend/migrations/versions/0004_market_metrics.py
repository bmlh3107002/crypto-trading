"""Bảng chỉ-thêm market_metrics: funding, open interest, long/short (ING-08, ING-09).

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

METRICS = (
    "'FUNDING_RATE', 'FUNDING_MARK_PRICE', 'OPEN_INTEREST', 'OPEN_INTEREST_VALUE', "
    "'GLOBAL_LONG_ACCOUNT', 'TOP_LONG_ACCOUNT', 'TOP_LONG_POSITION'"
)


def upgrade() -> None:
    op.create_table(
        "market_metrics",
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("metric", sa.String(32), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("value", sa.Numeric(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("flags", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("env", "symbol", "metric", "at", "revision"),
        sa.CheckConstraint("env IN ('TESTNET', 'MAINNET')", name="ck_metrics_env"),
        sa.CheckConstraint(f"metric IN ({METRICS})", name="ck_metrics_metric"),
        sa.CheckConstraint("revision >= 0 AND available_at >= at", name="ck_metrics_values"),
    )
    op.execute(
        "CREATE TRIGGER market_metrics_append_only BEFORE UPDATE OR DELETE ON market_metrics "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        "CREATE TRIGGER market_metrics_no_truncate BEFORE TRUNCATE ON market_metrics "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.drop_table("market_metrics")
