"""Luật rủi ro cứng và mức chi phí đã duyệt. Người dùng **không** đổi được trên giao diện: hạ một
con số ở đây là lệnh lớn lên. Đổi số nào → ghi quyết định ở ``docs/giai-doan/`` và tăng ``VERSION``.
"""

from __future__ import annotations

from decimal import Decimal

from crypto_trading.risk.sizing import Costs

#: 4 (2026-12-23): cổng duyệt; phần còn được lỗ không đủ cho lệnh nhỏ nhất thì tính như chạm mức
#: (DEC-63, DEC-64).
VERSION = "risk-policy-4"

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
#: Lệnh tự đánh: đã dùng chừng này phần trăm **của mức** ngày / tuần thì báo sớm (DEC-75).
NEAR_LOSS_PERCENT = Decimal(80)

#: Hai cặp cùng có tín hiệu ở một nến → chỉ xét cặp đứng trước (DEC-42).
PREFER = ("ETHUSDT", "BTCUSDT")

#: DEC-39: chưa đo gì ở đòn bẩy cao hơn nên chưa cho đặt cao hơn.
MAX_LEVERAGE = 30
