"""Bảng chỉ-thêm: spread_minutes (ING-13), symbol_rules (ING-06).

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = ("spread_minutes", "symbol_rules")
ENV = "env IN ('TESTNET', 'MAINNET')"


def upgrade() -> None:
    op.create_table(
        "spread_minutes",
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("minute", sa.DateTime(timezone=True), nullable=False),
        sa.Column("samples", sa.Integer(), nullable=False),
        sa.Column("spread_bps_avg", sa.Numeric(), nullable=False),
        sa.Column("spread_bps_median", sa.Numeric(), nullable=False),
        sa.Column("spread_bps_max", sa.Numeric(), nullable=False),
        sa.Column("bid", sa.Numeric(), nullable=False),
        sa.Column("ask", sa.Numeric(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("env", "symbol", "minute"),
        sa.CheckConstraint(ENV, name="ck_spread_env"),
        sa.CheckConstraint(
            "samples > 0 AND bid > 0 AND ask > bid AND spread_bps_max >= spread_bps_median",
            name="ck_spread_values",
        ),
    )
    op.create_table(
        "symbol_rules",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rules", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint(ENV, name="ck_rules_env"),
    )
    op.create_index("ix_symbol_rules_series", "symbol_rules", ["env", "symbol", "seq"])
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
