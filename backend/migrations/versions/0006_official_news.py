"""Bảng chỉ-thêm official_news: tin Fed, thay đổi trạng thái hệ thống Binance (ING-11).

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "official_news",
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("summary", sa.String(2000), nullable=False),
        sa.Column("url", sa.String(1000)),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("source", "key", "revision"),
        sa.CheckConstraint("source IN ('FED_NEWS', 'BINANCE_STATUS')", name="ck_news_source"),
        sa.CheckConstraint("revision >= 0", name="ck_news_revision"),
    )
    op.execute(
        "CREATE TRIGGER official_news_append_only BEFORE UPDATE OR DELETE ON official_news "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.execute(
        "CREATE TRIGGER official_news_no_truncate BEFORE TRUNCATE ON official_news "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.drop_table("official_news")
