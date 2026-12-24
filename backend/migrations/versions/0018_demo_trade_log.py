"""Bảng chỉ-thêm demo_trade_log: từng việc xảy ra với lệnh bot tự đặt trên sàn demo (EXE-03).

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

TABLE = "demo_trade_log"
STEPS = ("SEND", "NOT_FILLED", "FILLED", "STOP_SEND", "STOP_LIVE", "STOP_GONE", "MUST_CLOSE",
         "CLOSE_SEND", "INCIDENT", "CLOSED")


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("event_id", sa.String(64), nullable=False, unique=True),
        sa.Column("env", sa.String(16), nullable=False),
        sa.Column("trade_id", sa.String(40), nullable=False),
        sa.Column("step", sa.String(16), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", JSONB(), nullable=False),
        sa.CheckConstraint("env = 'TESTNET'", name="ck_demo_trade_log_env"),
        sa.CheckConstraint(f"step IN ({', '.join(repr(s) for s in STEPS)})",
                           name="ck_demo_trade_log_step"),
    )
    op.create_index("ix_demo_trade_log_trade", TABLE, ["trade_id", "seq"])
    for name, step in (("send", "SEND"), ("closed", "CLOSED")):
        op.create_index(f"uq_demo_trade_log_{name}", TABLE, ["trade_id"], unique=True,
                        postgresql_where=sa.text(f"step = '{step}'"))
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
