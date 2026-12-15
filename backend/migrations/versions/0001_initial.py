"""Bảng chỉ-thêm: safety_transitions, mode_changes, audit_log, login_events (DB-01, DB-02).

Revision ID: 0001
Revises:

Giá trị enum được **chép cứng** ở đây (migration không import code có thể đổi sau này).
Nguồn: gold_trading@72b7dd2 migrations/versions/0001_initial.py (bỏ account; thêm CHECK, xích
prev_*_id, login_events, chặn TRUNCATE).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SAFETY = "'ACTIVE', 'PAUSED', 'HALTED'"
MODES = "'BACKTEST', 'PAPER', 'SHADOW', 'LIVE'"
AUDIT = "'ACCEPTED', 'REJECTED', 'NOOP'"
LOGIN = "'SUCCESS', 'FAILURE', 'LOCKED_OUT'"
TABLES = ("safety_transitions", "mode_changes", "audit_log", "login_events")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
    op.create_table(
        "safety_transitions",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("transition_id", sa.String(64), nullable=False, unique=True),
        sa.Column("prev_transition_id", sa.String(64)),
        sa.Column("from_state", sa.String(16), nullable=False),
        sa.Column("to_state", sa.String(16), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("trigger_source", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.CheckConstraint(f"from_state IN ({SAFETY})", name="ck_safety_from_state"),
        sa.CheckConstraint(f"to_state IN ({SAFETY})", name="ck_safety_to_state"),
        sa.CheckConstraint("from_state <> to_state", name="ck_safety_real_change"),
        sa.UniqueConstraint(
            "prev_transition_id", name="uq_safety_prev", postgresql_nulls_not_distinct=True
        ),
    )
    op.create_table(
        "mode_changes",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("change_id", sa.String(64), nullable=False, unique=True),
        sa.Column("prev_change_id", sa.String(64)),
        sa.Column("from_mode", sa.String(16), nullable=False),
        sa.Column("to_mode", sa.String(16), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(f"from_mode IN ({MODES})", name="ck_mode_from_mode"),
        sa.CheckConstraint(f"to_mode IN ({MODES})", name="ck_mode_to_mode"),
        sa.CheckConstraint("from_mode <> to_mode", name="ck_mode_real_change"),
        sa.UniqueConstraint(
            "prev_change_id", name="uq_mode_prev", postgresql_nulls_not_distinct=True
        ),
    )
    op.create_table(
        "audit_log",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("detail", sa.String(512)),
        sa.CheckConstraint(f"outcome IN ({AUDIT})", name="ck_audit_outcome"),
    )
    op.create_index("ix_audit_log_at", "audit_log", ["at"])
    op.create_table(
        "login_events",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("client", sa.String(64), nullable=False),
        sa.Column("reason_code", sa.String(64)),
        sa.CheckConstraint(f"outcome IN ({LOGIN})", name="ck_login_outcome"),
    )
    op.create_index("ix_login_events_at", "login_events", ["at"])

    # Chỉ-thêm ở tầng DB: chặn UPDATE/DELETE (từng dòng) và TRUNCATE (cả bảng).
    op.execute(
        """
        CREATE FUNCTION forbid_mutation() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'Bảng % là chỉ-thêm (%)', TG_TABLE_NAME, TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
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
    op.execute("DROP FUNCTION IF EXISTS forbid_mutation();")
