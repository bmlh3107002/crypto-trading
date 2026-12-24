"""Bảng chỉ-thêm account_income: lãi lỗ, phí, funding, nạp rút trên tài khoản người dùng (MAN-05).

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

TABLE = "account_income"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("account", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("tran_id", sa.String(40), nullable=False),
        sa.Column("symbol", sa.String(40), nullable=False),
        sa.Column("asset", sa.String(20), nullable=False),
        sa.Column("amount", sa.Numeric(36, 18), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trade_id", sa.String(40), nullable=False),
        sa.UniqueConstraint("env", "account", "kind", "tran_id", "symbol", "asset", "trade_id",
                            name="uq_account_income_row"),
    )
    op.create_index("ix_account_income_at", TABLE, ["env", "account", "at"])
    op.execute(
        f"CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE} "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.drop_table(TABLE)
