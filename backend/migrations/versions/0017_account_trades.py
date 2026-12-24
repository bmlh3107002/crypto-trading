"""Ba bảng chỉ-thêm để nhìn lại lệnh tự đánh (MAN-06): từng lần khớp, SL đã chạm, luật lúc vào.

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

TABLES = ("account_fills", "account_stops", "account_entries")


def _head() -> list[sa.Column]:
    return [sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
            sa.Column("env", sa.String(16), nullable=False),
            sa.Column("account", sa.String(16), nullable=False),
            sa.Column("symbol", sa.String(40), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "account_fills",
        *_head(),
        sa.Column("fill_id", sa.BigInteger(), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("buy", sa.Boolean(), nullable=False),
        sa.Column("position_side", sa.String(8), nullable=False),
        sa.Column("price", sa.Numeric(36, 18), nullable=False),
        sa.Column("qty", sa.Numeric(36, 18), nullable=False),
        sa.Column("realized", sa.Numeric(36, 18), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("env", "account", "symbol", "fill_id", name="uq_account_fills_row"),
        sa.CheckConstraint("price > 0 AND qty > 0", name="ck_account_fills_positive"),
    )
    op.create_table(
        "account_stops",
        *_head(),
        sa.Column("algo_id", sa.BigInteger(), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("trigger", sa.Numeric(36, 18), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("env", "account", "symbol", "algo_id", name="uq_account_stops_row"),
    )
    op.create_table(
        "account_entries",
        *_head(),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detail", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint("env", "account", "symbol", "side", "seen_at",
                            name="uq_account_entries_row"),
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
