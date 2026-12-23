"""Bảng chỉ-thêm notices, notice_log: hàng đợi và các lần gửi tin Telegram (NTF-01).

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

TABLES = ("notices", "notice_log")


def upgrade() -> None:
    op.create_table(
        "notices",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("notice_id", sa.String(40), nullable=False, unique=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", sa.String(3000), nullable=False),
        sa.Column("urgent", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("closes", sa.String(40)),
        sa.CheckConstraint("expires_at IS NULL OR expires_at > at", name="ck_notices_expiry"),
    )
    op.create_table(
        "notice_log",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("notice_id", sa.String(40), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("uncertain", sa.Boolean(), nullable=False),
        sa.Column("message_id", sa.BigInteger()),
        sa.CheckConstraint("state IN ('SENDING', 'SENT', 'FAILED', 'DROPPED')",
                           name="ck_notice_log_state"),
        sa.CheckConstraint("attempt >= 1", name="ck_notice_log_attempt"),
        sa.CheckConstraint("(state IN ('FAILED', 'DROPPED')) = (error_code IS NOT NULL)",
                           name="ck_notice_log_error"),
        sa.CheckConstraint("(state = 'SENT') = (message_id IS NOT NULL)",
                           name="ck_notice_log_sent"),
    )
    for name, columns, where in (
            ("uq_notice_log_start", ["notice_id", "attempt"], "state = 'SENDING'"),
            ("uq_notice_log_end", ["notice_id", "attempt"], "state <> 'SENDING'"),
            ("uq_notice_log_final", ["notice_id"], "state IN ('SENT', 'DROPPED')")):
        op.create_index(name, "notice_log", columns, unique=True, postgresql_where=sa.text(where))
    for t in TABLES:
        op.execute(
            f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
        )
        op.execute(
            f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} "
            "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
        )


def downgrade() -> None:
    for t in reversed(TABLES):
        op.drop_table(t)
