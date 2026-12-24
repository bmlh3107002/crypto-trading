"""Luật ``reversal-1``: đảo chiều theo Bollinger và RSI trên nến H4 (EXE-08, DEC-88). Văn bản
người dùng duyệt 2026-12-24: ``docs/thiet-ke/32-thu-nhieu-chien-luoc-demo.md``.

**Chưa kiểm trên dữ liệu cũ, không có bằng chứng là có lãi.** Chỉ chạy bằng tiền giả trên sàn demo
để thử máy móc. Các số là mặc định phổ biến, không dò từ dữ liệu.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from crypto_trading.analysts.indicators import rsi
from crypto_trading.common.enums import Side
from crypto_trading.contracts.candle import DELTAS, Candle
from crypto_trading.contracts.strategy import StrategyResult
from crypto_trading.strategy import h4
from crypto_trading.strategy.breakout import TIMEFRAME

STRATEGY = "reversal-1"
BAND_BARS, BAND_SD = 20, 2
RSI_BARS, RSI_LOW, RSI_HIGH = 14, 30, 70
STOP_ATR, DRIFT_ATR = Decimal(2), Decimal("0.5")
#: Kể từ lúc nến tín hiệu đóng.
HOLD = timedelta(days=5)
#: Đủ nến để xét lại mọi nến đóng trong lúc giữ, kể cả khi bot vừa tắt lâu.
LOOK_BACK = BAND_BARS + HOLD // DELTAS[TIMEFRAME]
STEP = Decimal("0.00000001")


def middle(rows: Sequence[Candle]) -> Decimal:
    """Đường trung bình 20 nến cuối."""
    return sum((c.close for c in rows[-BAND_BARS:]), Decimal(0)) / BAND_BARS


def look(rows: Sequence[Candle], a: Decimal) -> h4.Found:
    mid, close = middle(rows), rows[-1].close
    # Độ lệch chuẩn của cả 20 nến (chia 20), đúng định nghĩa của Bollinger.
    sd = (sum(((c.close - mid) ** 2 for c in rows[-BAND_BARS:]), Decimal(0)) / BAND_BARS).sqrt()
    high = (mid + BAND_SD * sd).quantize(STEP)
    low = max((mid - BAND_SD * sd).quantize(STEP), STEP)
    r = rsi([float(c.close) for c in rows], RSI_BARS)[-1]
    signal = Side.LONG if close < low and r < RSI_LOW else \
        Side.SHORT if close > high and r > RSI_HIGH else None
    seen = {"middle": str(mid.quantize(STEP)), "rsi": f"{r:.4f}"}
    if signal is None:
        return h4.Found(high, low, seen=seen)
    stop = close - signal.sign * STOP_ATR * a
    # Không có đỉnh / đáy nào vừa phá: giá qua SL thì đề xuất mới hết đúng.
    return h4.Found(high, low, signal, level=stop, stop=stop, max_drift=DRIFT_ATR * a, seen=seen)


def evaluate(rows: Sequence[Candle], *, symbol: str, now: datetime) -> StrategyResult:
    return h4.judge(rows, strategy=STRATEGY, look=look, symbol=symbol, now=now)


def exit_at(bar_close: datetime) -> datetime:
    return bar_close + HOLD


def reached(side: Side, rows: Sequence[Candle], since: datetime) -> bool:
    """Có nến nào đóng **sau** ``since`` mà về tới đường trung bình 20 của chính lúc đó không. Xét
    mọi nến chứ không chỉ nến cuối: bot tắt vài nến thì vẫn biết là đáng lẽ đã ra. Quanh một nến
    thiếu thì chưa biết, bỏ qua nến đó; SL và hạn 5 ngày vẫn còn."""
    span = (BAND_BARS - 1) * DELTAS[TIMEFRAME]
    for i in range(BAND_BARS, len(rows) + 1):
        w = rows[i - BAND_BARS:i]
        last = w[-1]
        if last.close_time > since and last.open_time - w[0].open_time == span \
                and side.sign * (last.close - middle(w)) >= 0:
            return True
    return False
