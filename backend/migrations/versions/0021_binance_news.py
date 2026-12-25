"""official_news nhận thêm thông báo của Binance, kèm mục sàn xếp (ING-11, DEC-18).

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

_NAME, _TABLE = "ck_news_source", "official_news"
_OLD = "'FED_NEWS', 'BINANCE_STATUS'"


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("category", sa.String(100)))
    op.drop_constraint(_NAME, _TABLE, type_="check")
    op.create_check_constraint(_NAME, _TABLE, f"source IN ({_OLD}, 'BINANCE_NEWS')")


def downgrade() -> None:
    op.drop_constraint(_NAME, _TABLE, type_="check")
    # Bảng chỉ-thêm, không xóa được thông báo đã ghi: chỉ áp cho dòng mới.
    op.execute(f"ALTER TABLE {_TABLE} ADD CONSTRAINT {_NAME} CHECK (source IN ({_OLD})) NOT VALID")
    op.drop_column(_TABLE, "category")
