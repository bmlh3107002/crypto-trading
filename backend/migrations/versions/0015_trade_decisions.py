"""Bảng chỉ-thêm trade_decisions: quyết định của cổng duyệt (RSK-04). Sổ rủi ro nhận thêm dòng
``STOP`` (DEC-63).

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

TABLE = "trade_decisions"
KIND = "ck_risk_ledger_kind"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("decision_id", sa.String(64), nullable=False, unique=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("proposal_id", sa.String(40), nullable=False),
        sa.Column("strategy", sa.String(32), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", JSONB(), nullable=False),
        sa.CheckConstraint("outcome IN ('APPROVED', 'REFUSED')",
                           name="ck_trade_decisions_outcome"),
    )
    op.create_index("ix_trade_decisions_proposal", TABLE, ["proposal_id", "seq"])
    op.create_index("uq_trade_decisions_approved", TABLE, ["proposal_id"], unique=True,
                    postgresql_where=sa.text("outcome = 'APPROVED'"))
    op.execute(
        f"CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE} "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )
    op.drop_constraint(KIND, "risk_ledger", type_="check")
    op.create_check_constraint(KIND, "risk_ledger",
                               "kind IN ('RESERVE', 'RELEASE', 'CLOSE', 'STOP')")


def downgrade() -> None:
    # Còn dòng STOP thì lệnh này báo lỗi và không đổi gì: sổ là chỉ-thêm, không xóa để lùi bản.
    op.drop_constraint(KIND, "risk_ledger", type_="check")
    op.create_check_constraint(KIND, "risk_ledger", "kind IN ('RESERVE', 'RELEASE', 'CLOSE')")
    op.drop_table(TABLE)
