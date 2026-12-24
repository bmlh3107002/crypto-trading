"""Hồ sơ tiền thật thành năm số (DEC-87). Các bản cũ được điền đúng mức đang chạy lúc đó: lỗ ngày
5 %, lỗ tuần 10 % (DEC-05), nên không mức nào tự đổi khi nâng cấp.

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

TABLE, RULE = "risk_profiles", "ck_risk_profiles_values"
OLD = "version >= 1 AND paper_capital > 0 AND risk_percent > 0 AND max_leverage >= 1"
#: Mức cứng trước bản này.
BEFORE = {"daily_loss_percent": "5", "weekly_loss_percent": "10"}


def _rule(text: str) -> None:
    op.drop_constraint(RULE, TABLE, type_="check")
    op.create_check_constraint(RULE, TABLE, text)


def upgrade() -> None:
    op.alter_column(TABLE, "risk_percent", type_=sa.Numeric(5, 2), existing_nullable=False)
    for name, value in BEFORE.items():
        # Bảng cấm UPDATE: điền bằng giá trị mặc định lúc thêm cột, rồi bỏ mặc định.
        op.add_column(TABLE, sa.Column(name, sa.Numeric(5, 2), nullable=False,
                                       server_default=value))
        op.alter_column(TABLE, name, server_default=None)
    _rule(OLD + "".join(f" AND {name} > 0" for name in BEFORE))


def downgrade() -> None:
    _rule(OLD)
    for name in BEFORE:
        op.drop_column(TABLE, name)
    # ``risk_percent`` để nguyên độ rộng mới: số đã lưu có thể là 100, cột cũ không chứa được.
