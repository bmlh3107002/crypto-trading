"""Bảng chỉ-thêm source_checks: các lần tải lịch kinh tế, xong hay hỏng (EVT-01).

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "source_checks",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error", sa.String(64)),
        sa.Column("invalid", sa.Boolean(), nullable=False),
        sa.CheckConstraint("source IN ('FED_CALENDAR', 'BEA_CALENDAR', 'BLS_CALENDAR')",
                           name="ck_source_checks_source"),
        sa.CheckConstraint("NOT invalid OR error IS NOT NULL", name="ck_source_checks_invalid"),
    )
    op.execute(
        "CREATE TRIGGER source_checks_append_only BEFORE UPDATE OR DELETE ON source_checks "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        "CREATE TRIGGER source_checks_no_truncate BEFORE TRUNCATE ON source_checks "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.drop_table("source_checks")
