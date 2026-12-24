"""Phần chung của các luật chỉ chạy bằng tiền giả (EXE-08): kiểm nến, ATR, hạn vào lệnh.

``breakout-1`` không đi qua đây: nó là đúng bản đã kiểm trên 2020–2026, giữ nguyên từng dòng.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from crypto_trading.analysts.technical import describe_input, problems, quality_flags
from crypto_trading.common.enums import Side, SourceStatus
from crypto_trading.contracts.candle import DELTAS, Candle
from crypto_trading.contracts.strategy import StrategyResult, TradeProposal, proposal_id
from crypto_trading.ingestion.candle_feed import GRACE, expected_open
from crypto_trading.strategy.breakout import TIMEFRAME, VALID_FOR, WINDOW, atr_of


@dataclass(frozen=True)
class Found:
    """Một luật thấy gì ở nến cuối. ``signal`` trống thì ba số sau không dùng."""
    high: Decimal
    low: Decimal
    signal: Side | None = None
    level: Decimal = Decimal(0)
    stop: Decimal = Decimal(0)
    max_drift: Decimal = Decimal(0)
    #: Số khác luật đã dùng, chỉ để xem lại.
    seen: dict[str, str] = field(default_factory=dict)


#: (nến đã đóng cũ → mới, ATR) → luật thấy gì.
Look = Callable[[Sequence[Candle], Decimal], Found]


def judge(rows: Sequence[Candle], *, strategy: str, look: Look, symbol: str,
          now: datetime) -> StrategyResult:
    """``rows``: nến H4 đã đóng, đã biết tại ``now``, cũ → mới."""
    rows = rows[-WINDOW:]
    as_of = rows[-1].close_time if rows else now
    base: dict[str, Any] = {
        "strategy": strategy, "symbol": symbol, "timeframe": TIMEFRAME, "as_of": as_of,
        "computed_at": now, "expires_at": as_of + DELTAS[TIMEFRAME] + GRACE}
    if bad := problems(rows, TIMEFRAME, expected_open(now - GRACE, TIMEFRAME), WINDOW):
        return StrategyResult(**base, input=describe_input(rows), status=bad[0][1],
                              reasons=tuple(code for code, _ in bad))
    a = atr_of(rows)
    f, close = look(rows, a), rows[-1].close
    proposal = None
    if f.signal is not None and now < as_of + VALID_FOR:
        proposal = TradeProposal(
            proposal_id=proposal_id(strategy, symbol, as_of), strategy=strategy, symbol=symbol,
            side=f.signal, bar_close=as_of, created_at=now, expires_at=as_of + VALID_FOR,
            close=close, level=f.level, atr=a, stop=f.stop, max_drift=f.max_drift)
    return StrategyResult(
        **base, input=describe_input(rows) | f.seen, status=SourceStatus.HEALTHY,
        quality_flags=tuple(quality_flags(rows)), close=close, atr=a, channel_high=f.high,
        channel_low=f.low, signal=f.signal, proposal=proposal)
