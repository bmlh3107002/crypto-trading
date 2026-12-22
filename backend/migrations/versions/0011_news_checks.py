"""source_checks nhận thêm FED_NEWS: các lần tải tin Fed (NWS-01).

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_NAME, _TABLE = "ck_source_checks_source", "source_checks"
_OLD = "'FED_CALENDAR', 'BEA_CALENDAR', 'BLS_CALENDAR'"


def upgrade() -> None:
    op.drop_constraint(_NAME, _TABLE, type_="check")
    op.create_check_constraint(_NAME, _TABLE, f"source IN ({_OLD}, 'FED_NEWS')")


def downgrade() -> None:
    op.drop_constraint(_NAME, _TABLE, type_="check")
    # Bảng chỉ-thêm, không xóa được dòng FED_NEWS đã ghi: chỉ áp cho dòng mới.
    op.execute(f"ALTER TABLE {_TABLE} ADD CONSTRAINT {_NAME} CHECK (source IN ({_OLD})) NOT VALID")
