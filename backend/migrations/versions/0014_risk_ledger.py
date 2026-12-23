"""Bảng chỉ-thêm risk_ledger: sổ rủi ro (LED-01).

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

TABLE = "risk_ledger"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("trade_id", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("risk", sa.Numeric(20, 8), nullable=False),
        sa.Column("pnl", sa.Numeric(20, 8)),
        sa.Column("day_stop", sa.Boolean(), nullable=False),
        sa.Column("week_stop", sa.Boolean(), nullable=False),
        sa.Column("profile_version", sa.Integer()),
        sa.Column("reason", sa.String(64)),
        sa.CheckConstraint("mode = 'PAPER'", name="ck_risk_ledger_mode"),
        sa.CheckConstraint("kind IN ('RESERVE', 'RELEASE', 'CLOSE')", name="ck_risk_ledger_kind"),
        sa.CheckConstraint("side IN ('LONG', 'SHORT')", name="ck_risk_ledger_side"),
        sa.CheckConstraint("risk > 0", name="ck_risk_ledger_risk"),
        sa.CheckConstraint("(kind = 'CLOSE') = (pnl IS NOT NULL)", name="ck_risk_ledger_pnl"),
        sa.CheckConstraint("(kind = 'RESERVE') = (profile_version IS NOT NULL)",
                           name="ck_risk_ledger_profile"),
        sa.CheckConstraint("(kind = 'RELEASE') = (reason IS NOT NULL)",
                           name="ck_risk_ledger_reason"),
    )
    for name, where in (("uq_risk_ledger_start", "kind = 'RESERVE'"),
                        ("uq_risk_ledger_end", "kind <> 'RESERVE'")):
        op.create_index(name, TABLE, ["mode", "trade_id"], unique=True,
                        postgresql_where=sa.text(where))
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
