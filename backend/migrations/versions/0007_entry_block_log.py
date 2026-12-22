"""Bảng chỉ-thêm entry_block_log: các lần chặn / hết chặn mở lệnh mới (FAST-07).

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "entry_block_log",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("log_id", sa.String(64), nullable=False, unique=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32)),
        sa.Column("symbol", sa.String(20)),
        sa.Column("event", sa.String(32)),
        sa.Column("until", sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('START', 'BLOCKED', 'CLEARED')", name="ck_block_log_kind"),
        sa.CheckConstraint("(kind = 'START') = (reason IS NULL)", name="ck_block_log_reason"),
    )
    op.execute(
        "CREATE TRIGGER entry_block_log_append_only BEFORE UPDATE OR DELETE ON entry_block_log "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        "CREATE TRIGGER entry_block_log_no_truncate BEFORE TRUNCATE ON entry_block_log "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.drop_table("entry_block_log")
