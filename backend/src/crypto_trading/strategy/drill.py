"""Lệnh tập ``drill-1`` (EXE-04, DEC-80): mỗi giờ một lệnh nhỏ nhất, mua bán xen kẽ, để chạy thật
nhiều vòng mà lộ lỗi. **Không phải chiến lược**, không dự đoán gì. Chỉ chạy trên sàn demo.

Mỗi giờ đồng hồ có đúng một mã lệnh, nên sập máy rồi mở lại không vào hai lần trong một giờ.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from decimal import ROUND_CEILING, Decimal

from crypto_trading.common.enums import Side
from crypto_trading.common.time import floor_epoch_ms
from crypto_trading.contracts.execution import OrderPlan
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk.policy import PREFER
from crypto_trading.risk.sizing import stop_on_tick

DRILL = "drill-1"
#: Đủ chừng này lệnh tập đã đóng thì chuyển sang chiến lược.
NEEDED = 100
LEVERAGE = 10
STOP_AWAY, WORST_AWAY = Decimal("0.005"), Decimal("0.002")
HOLD, VALID = timedelta(minutes=30), timedelta(seconds=30)
#: Hơn giá trị tối thiểu của sàn chừng này, để giá nhích xuống lúc gửi vẫn đủ.
SPARE = Decimal("1.1")


def smallest_qty(rules: SymbolRules, price: Decimal) -> Decimal:
    step = max(rules.step_size, rules.market_step_size)
    need = max(rules.min_qty, rules.market_min_qty, rules.min_notional * SPARE / price)
    return (need / step).to_integral_value(ROUND_CEILING) * step


def turn(now: datetime) -> tuple[str, str, Side]:
    """(mã lệnh, cặp, chiều) của giờ này."""
    hour = floor_epoch_ms(now) // 3_600_000
    trade_id = hashlib.sha256(f"{DRILL}|{hour}".encode()).hexdigest()[:40]
    return trade_id, PREFER[hour // 2 % 2], Side.SHORT if hour % 2 else Side.LONG


def plan(now: datetime, mark: Decimal, rules: SymbolRules) -> OrderPlan:
    trade_id, symbol, side = turn(now)
    if rules.symbol != symbol:
        raise ValueError("bộ lọc của cặp khác")
    return OrderPlan(
        trade_id=trade_id, source=DRILL, symbol=symbol, side=side, qty=smallest_qty(rules, mark),
        stop=stop_on_tick(side, mark * (1 - side.sign * STOP_AWAY), rules.tick_size),
        leverage=LEVERAGE, worst_price=mark * (1 + side.sign * WORST_AWAY),
        valid_until=now + VALID, exit_at=now + HOLD)
