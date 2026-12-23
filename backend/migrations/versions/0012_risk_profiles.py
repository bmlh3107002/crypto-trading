"""Bảng chỉ-thêm risk_profiles: các phiên bản hồ sơ rủi ro (RPF-01).

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "risk_profiles",
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("paper_capital", sa.Numeric(12, 2), nullable=False),
        sa.Column("risk_percent", sa.Numeric(4, 2), nullable=False),
        sa.Column("max_leverage", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "version >= 1 AND paper_capital > 0 AND risk_percent > 0 AND max_leverage >= 1",
            name="ck_risk_profiles_values"),
    )
    op.execute(
        "CREATE TRIGGER risk_profiles_append_only BEFORE UPDATE OR DELETE ON risk_profiles "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        "CREATE TRIGGER risk_profiles_no_truncate BEFORE TRUNCATE ON risk_profiles "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.drop_table("risk_profiles")
