"""Bảng nến chỉ-thêm: candles, candle_quarantine (ING-01).

Revision ID: 0002
Revises: 0001

Giá trị enum chép cứng (migration không import code có thể đổi sau này).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = ("candles", "candle_quarantine")


def upgrade() -> None:
    num = [sa.Column(c, sa.Numeric(), nullable=False)
           for c in ("open", "high", "low", "close", "volume", "quote_volume")]
    op.create_table(
        "candles",
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        *num,
        sa.Column("trades", sa.BigInteger(), nullable=False),
        sa.Column("taker_buy_volume", sa.Numeric(), nullable=False),
        sa.Column("taker_buy_quote_volume", sa.Numeric(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("flags", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("env", "symbol", "timeframe", "open_time", "revision"),
        sa.CheckConstraint("env IN ('TESTNET', 'MAINNET')", name="ck_candles_env"),
        sa.CheckConstraint("timeframe IN ('1h', '4h', '1d')", name="ck_candles_timeframe"),
        sa.CheckConstraint("revision >= 0", name="ck_candles_revision"),
        sa.CheckConstraint(
            "low > 0 AND low <= open AND low <= close AND high >= open AND high >= close",
            name="ck_candles_ohlc",
        ),
    )
    op.create_table(
        "candle_quarantine",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False, unique=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("raw", postgresql.JSONB(), nullable=False),
    )
    for table in TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
        )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
