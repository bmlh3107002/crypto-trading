"""Chiến lược v1 ``breakout-1``: phá vỡ đỉnh / đáy 20 nến H4 (STR-02, DEC-40..43). Văn bản người
dùng duyệt 2026-12-23: ``docs/thiet-ke/12-chien-luoc-v1.md``.

**Đã kiểm 2026-12-23 trên 2020–2026: KHÔNG ĐẠT** (``docs/thiet-ke/13-kiem-chien-luoc.md``). Không
được dùng để đặt lệnh. Giữ lại để xem và để tính lại nhật ký. Đổi bất kỳ số nào là một chiến lược
khác: đổi ``STRATEGY``, người dùng duyệt, kiểm lại từ đầu.

Hàm thuần của nến đã đóng. Không biết cổng chặn, nhận định, vốn hay lệnh đang mở.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from crypto_trading.analysts.indicators import atr
from crypto_trading.analysts.technical import describe_input, problems, quality_flags
from crypto_trading.common.enums import Side, SourceStatus, Timeframe
from crypto_trading.contracts.candle import DELTAS, Candle
from crypto_trading.contracts.strategy import StrategyResult, TradeProposal, proposal_id
from crypto_trading.ingestion.candle_feed import GRACE, MARKET_ENV, SYMBOLS, expected_open
from crypto_trading.ingestion.candles import Series
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.storage.candles import CandleStore
from crypto_trading.strategy.registry import JOBS

STRATEGY = "breakout-1"
JOB = JOBS[STRATEGY]
TIMEFRAME = Timeframe.H4
WINDOW = 500
ENTRY_BARS, EXIT_BARS, ATR_BARS = 20, 10, 14
STOP_ATR, DRIFT_ATR = Decimal(2), Decimal("0.5")
VALID_FOR = timedelta(minutes=60)


def atr_of(rows: Sequence[Candle]) -> Decimal:
    """ATR tính bằng float rồi chốt ở 8 số lẻ; từ đó trở đi mọi phép tính giá là ``Decimal``."""
    values = atr([float(c.high) for c in rows], [float(c.low) for c in rows],
                 [float(c.close) for c in rows], ATR_BARS)
    return Decimal(repr(round(values[-1], 8)))


def trail(side: Side, stop: Decimal, rows: Sequence[Candle]) -> Decimal:
    """SL sau khi nến cuối của ``rows`` đóng: đáy (mua) / đỉnh (bán) của ``EXIT_BARS`` nến gần nhất,
    **không bao giờ nới ra** so với ``stop``. Thiếu nến → giữ nguyên."""
    last = rows[-EXIT_BARS:]
    if len(last) < EXIT_BARS or last[-1].open_time - last[0].open_time != \
            (EXIT_BARS - 1) * DELTAS[TIMEFRAME]:
        return stop
    if side is Side.LONG:
        return max(stop, min(c.low for c in last))
    return min(stop, max(c.high for c in last))


def evaluate(rows: Sequence[Candle], *, symbol: str, now: datetime) -> StrategyResult:
    """``rows``: nến H4 đã đóng, đã biết tại ``now``, cũ → mới."""
    rows = rows[-WINDOW:]
    as_of = rows[-1].close_time if rows else now
    base: dict[str, Any] = {
        "strategy": STRATEGY, "symbol": symbol, "timeframe": TIMEFRAME, "as_of": as_of,
        "computed_at": now, "expires_at": as_of + DELTAS[TIMEFRAME] + GRACE,
        "input": describe_input(rows)}
    if bad := problems(rows, TIMEFRAME, expected_open(now - GRACE, TIMEFRAME), WINDOW):
        return StrategyResult(**base, status=bad[0][1], reasons=tuple(code for code, _ in bad))

    bar, before = rows[-1], rows[-1 - ENTRY_BARS:-1]
    high, low, a = max(c.high for c in before), min(c.low for c in before), atr_of(rows)
    signal = Side.LONG if bar.close > high else Side.SHORT if bar.close < low else None
    proposal = None
    if signal is not None and now < as_of + VALID_FOR:
        proposal = TradeProposal(
            proposal_id=proposal_id(STRATEGY, symbol, as_of), strategy=STRATEGY, symbol=symbol,
            side=signal, bar_close=as_of, created_at=now, expires_at=as_of + VALID_FOR,
            close=bar.close, level=high if signal is Side.LONG else low, atr=a,
            stop=bar.close - signal.sign * STOP_ATR * a, max_drift=DRIFT_ATR * a)
    return StrategyResult(
        **base, status=SourceStatus.HEALTHY, quality_flags=tuple(quality_flags(rows)),
        close=bar.close, atr=a, channel_high=high, channel_low=low, signal=signal,
        proposal=proposal)


def strategy_handler(store: CandleStore, name: str = STRATEGY,
                     judge: Callable[..., StrategyResult] = evaluate) -> Handler:
    """Job xét nến H4 vừa đóng theo luật ``judge``."""
    subjects = {f"{MARKET_ENV.value}:{s}:{TIMEFRAME.value}": s for s in SYMBOLS}

    def run(event: Event, now: datetime) -> dict[str, Any]:
        symbol = subjects[event.subject]
        rows = store.read(Series(MARKET_ENV, symbol, TIMEFRAME), as_of=now, limit=WINDOW)
        return judge(rows, symbol=symbol, now=now).model_dump(mode="json")

    # Chỉ xét nến mới nhất: nến cũ hơn đã quá hạn vào lệnh.
    return Handler(JOBS[name], name, lambda e: e.event_type is EventType.CANDLE_CLOSED
                   and e.subject in subjects, run, latest_only=True, deadline=timedelta(seconds=15))
