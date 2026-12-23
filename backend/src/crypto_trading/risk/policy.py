"""Luật rủi ro cứng và mức chi phí đã duyệt. Người dùng **không** đổi được trên giao diện: hạ một
con số ở đây là lệnh lớn lên. Đổi số nào → ghi quyết định ở ``docs/giai-doan/`` và tăng ``VERSION``.
"""

from __future__ import annotations

from decimal import Decimal

from crypto_trading.risk.sizing import Costs

#: 3 (2026-12-23): mốc ngày / tuần, thu nhỏ lệnh gần mức lỗ, tính trên vốn hiện tại (DEC-58..61).
VERSION = "risk-policy-3"

#: DEC-38, DEC-43 (người dùng duyệt 2026-12-23). Trượt giá là giả định, hiệu chỉnh khi có lệnh
#: Testnet (GĐ9). Funding 0,10 %: lệnh của chiến lược v1 giữ nhiều ngày, đo 2 năm trả nhiều nhất
#: chừng đó trước khi SL qua giá vào.
COSTS = Costs(taker_fee=Decimal("0.0005"), entry_slippage=Decimal("0.0002"),
              stop_slippage=Decimal("0.001"), funding=Decimal("0.001"))

# Phần trăm vốn (DEC-05, DEC-36).
MAX_RISK_PERCENT = Decimal(2)
MAX_OPEN_RISK_PERCENT = Decimal(2)
DAILY_LOSS_PERCENT = Decimal(5)
WEEKLY_LOSS_PERCENT = Decimal(10)

#: DEC-39: chưa đo gì ở đòn bẩy cao hơn nên chưa cho đặt cao hơn.
MAX_LEVERAGE = 30
