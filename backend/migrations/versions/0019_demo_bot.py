"""Bot tự đánh tiền giả (EXE-04, EXE-05): hồ sơ năm ô, sổ rủi ro riêng cho Testnet, việc dời SL.

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

TABLE = "demo_profiles"
OLD_STEPS = ("SEND", "NOT_FILLED", "FILLED", "STOP_SEND", "STOP_LIVE", "STOP_GONE", "MUST_CLOSE",
             "CLOSE_SEND", "INCIDENT", "CLOSED")
STEPS = (*OLD_STEPS, "STOP_MOVE")


def _steps(names: tuple[str, ...]) -> None:
    op.drop_constraint("ck_demo_trade_log_step", "demo_trade_log", type_="check")
    op.create_check_constraint("ck_demo_trade_log_step", "demo_trade_log",
                               f"step IN ({', '.join(repr(s) for s in names)})")


def _modes(rule: str) -> None:
    op.drop_constraint("ck_risk_ledger_mode", "risk_ledger", type_="check")
    op.create_check_constraint("ck_risk_ledger_mode", "risk_ledger", rule)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("paper_capital", sa.Numeric(12, 2), nullable=False),
        sa.Column("risk_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("max_leverage", sa.Integer(), nullable=False),
        sa.Column("daily_loss_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("weekly_loss_percent", sa.Numeric(5, 2), nullable=False),
        sa.CheckConstraint(
            "version >= 1 AND paper_capital > 0 AND risk_percent > 0 AND max_leverage >= 1 "
            "AND daily_loss_percent > 0 AND weekly_loss_percent > 0",
            name="ck_demo_profiles_values"),
    )
    op.execute(
        f"CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE} "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )
    _steps(STEPS)
    _modes("mode IN ('PAPER', 'TESTNET')")


def downgrade() -> None:
    _modes("mode = 'PAPER'")
    _steps(OLD_STEPS)
    op.drop_table(TABLE)
