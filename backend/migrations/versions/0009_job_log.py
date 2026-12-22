"""Bảng chỉ-thêm job_log: các lần chạy job theo sự kiện (ORC-02).

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_log",
        sa.Column("seq", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("job_id", sa.String(40), nullable=False),
        sa.Column("event_id", sa.String(40), nullable=False),
        sa.Column("job_type", sa.String(32), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("result", postgresql.JSONB(none_as_null=True)),
        sa.CheckConstraint("state IN ('RUNNING', 'SUCCEEDED', 'FAILED', 'DEAD')",
                           name="ck_job_log_state"),
        sa.CheckConstraint("attempt >= 1", name="ck_job_log_attempt"),
        sa.CheckConstraint("(state IN ('FAILED', 'DEAD')) = (error_code IS NOT NULL)",
                           name="ck_job_log_error"),
        sa.CheckConstraint("(state = 'SUCCEEDED') = (result IS NOT NULL)",
                           name="ck_job_log_result"),
    )
    op.create_index("ix_job_log_event_id", "job_log", ["event_id"])
    op.create_index("uq_job_log_start", "job_log", ["job_id", "attempt"], unique=True,
                    postgresql_where=sa.text("state = 'RUNNING'"))
    op.create_index("uq_job_log_end", "job_log", ["job_id", "attempt"], unique=True,
                    postgresql_where=sa.text("state <> 'RUNNING'"))
    op.create_index("uq_job_log_final", "job_log", ["job_id"], unique=True,
                    postgresql_where=sa.text("state IN ('SUCCEEDED', 'DEAD')"))
    op.execute(
        "CREATE TRIGGER job_log_append_only BEFORE UPDATE OR DELETE ON job_log "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        "CREATE TRIGGER job_log_no_truncate BEFORE TRUNCATE ON job_log "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.drop_table("job_log")
