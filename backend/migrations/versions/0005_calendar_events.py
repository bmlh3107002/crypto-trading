"""Bảng chỉ-thêm calendar_events: lịch kinh tế Mỹ có phiên bản (ING-10).

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "calendar_events",
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("event", sa.String(32), nullable=False),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("all_day", sa.Boolean(), nullable=False),
        sa.Column("removed", sa.Boolean(), nullable=False),
        sa.Column("detail", postgresql.JSONB(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("source", "key", "revision"),
        sa.CheckConstraint("source IN ('FED_CALENDAR', 'BEA_CALENDAR', 'BLS_CALENDAR')",
                           name="ck_calendar_source"),
        sa.CheckConstraint(
            "event IN ('FOMC_STATEMENT', 'FOMC_PRESS_CONFERENCE', 'FOMC_MINUTES', 'CPI', 'NFP', "
            "'PCE', 'GDP')", name="ck_calendar_event"),
        sa.CheckConstraint("revision >= 0", name="ck_calendar_revision"),
    )
    op.execute(
        "CREATE TRIGGER calendar_events_append_only BEFORE UPDATE OR DELETE ON calendar_events "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        "CREATE TRIGGER calendar_events_no_truncate BEFORE TRUNCATE ON calendar_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.drop_table("calendar_events")
