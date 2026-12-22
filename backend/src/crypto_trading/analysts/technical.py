"""Phân tích kỹ thuật bản luật trên nến H1, kèm xu hướng H4 / D1 (TEC-02..04). Thiết kế:
``docs/thiet-ke/05-phan-tich-ky-thuat.md``.

Mô tả trạng thái giá bằng quy tắc cố định. **Không** dự báo, **không** ra tín hiệu mua/bán; các
ngưỡng là quy ước khởi đầu, chưa hiệu chỉnh. Đổi bất kỳ số nào → tăng ``VERSION``.

Nguồn: gold_trading@72b7dd2 ``analysts/technical.py``, ``technical_ext.py``,
``market/quality.py``. Khác: crypto chạy 24/7 nên thiếu một nến là chặn; cửa sổ luôn đúng ``WINDOW``
nến; nến cực đoan là giao dịch thật (thanh lý dây chuyền) nên chỉ gắn cờ, không bỏ khỏi vùng giá;
thiếu một khung lớn thì không nói "thuận" theo khung còn lại.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from crypto_trading.analysts.indicators import atr, ema, rsi
from crypto_trading.common.enums import SourceStatus, Timeframe
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.contracts.candle import DELTAS, Candle, CandleFlag
from crypto_trading.ingestion.candle_feed import GRACE, MARKET_ENV, SYMBOLS, expected_open
from crypto_trading.ingestion.candles import Series
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.storage.candles import CandleStore

ANALYST, VERSION = "TECHNICAL", "technical-2"
TIMEFRAME = Timeframe.H1  # DEC-03
HIGHER = (Timeframe.H4, Timeframe.D1)
#: Đúng chừng này nến, không hơn không kém: EMA / RSI / ATR phụ thuộc điểm bắt đầu.
WINDOW = 500
SWING_K = 3
SLOPE_BARS, SLOPE_MIN_ATR = 10, 0.1
LEVEL_TOL_ATR, LEVEL_MAX_WIDTH_ATR, LEVEL_MIN_TOUCHES = 0.5, 1.0, 2
HIGH_VOL_RATIO = 2.0
EXTREME_RANGE, EXTREME_BARS = 8.0, 24
FROZEN_RUN = 4
RSI_HIGH, RSI_LOW = 70, 30


@dataclass(frozen=True)
class Swing:
    kind: str  # HIGH | LOW
    open_time: datetime
    price: float


def find_swings(candles: Sequence[Candle], k: int = SWING_K) -> list[Swing]:
    """Đỉnh / đáy cao / thấp hơn hẳn ``k`` nến mỗi bên. ``k`` nến cuối chưa đủ bên phải nên không
    bao giờ là đỉnh / đáy: không đoán trước."""
    out = []
    for i in range(k, len(candles) - k):
        c, near = candles[i], [*candles[i - k:i], *candles[i + 1:i + 1 + k]]
        if all(c.high > x.high for x in near):
            out.append(Swing("HIGH", c.open_time, float(c.high)))
        if all(c.low < x.low for x in near):
            out.append(Swing("LOW", c.open_time, float(c.low)))
    return out


def cluster_levels(prices: Sequence[float], tol: float, max_width: float) -> list[dict[str, Any]]:
    """Gom đỉnh / đáy gần nhau thành vùng giá; giữ vùng chạm ≥ ``LEVEL_MIN_TOUCHES`` lần. Giới hạn
    độ rộng để các giá cách đều nhau không bị nối thành một vùng dài vô nghĩa."""
    groups: list[list[float]] = []
    for p in sorted(prices):
        if groups and p - groups[-1][-1] <= tol and p - groups[-1][0] <= max_width:
            groups[-1].append(p)
        else:
            groups.append([p])
    return [{"low": g[0], "high": g[-1], "touches": len(g)} for g in groups
            if len(g) >= LEVEL_MIN_TOUCHES]


def structure(swings: Sequence[Swing]) -> str:
    highs = [s.price for s in swings if s.kind == "HIGH"][-2:]
    lows = [s.price for s in swings if s.kind == "LOW"][-2:]
    if len(highs) < 2 or len(lows) < 2:
        return "UNKNOWN"
    if highs[1] > highs[0] and lows[1] > lows[0]:
        return "BULLISH"
    if highs[1] < highs[0] and lows[1] < lows[0]:
        return "BEARISH"
    return "MIXED"


def problems(rows: Sequence[Candle], tf: Timeframe, last_due: datetime,
             need: int = WINDOW) -> list[tuple[str, SourceStatus]]:
    """Lý do không được phân tích trên các nến này. ``last_due``: giờ mở của nến phải có;
    ``need``: số nến tối thiểu."""
    if not rows:
        return [("NO_CANDLES", SourceStatus.MISSING)]
    out, step = [], DELTAS[tf]
    if rows[-1].open_time < last_due:
        out.append(("STALE_INPUT", SourceStatus.STALE))
    if len(rows) < need:
        out.append(("INSUFFICIENT_HISTORY", SourceStatus.INVALID))
    if any(b.open_time - a.open_time != step for a, b in zip(rows, rows[1:], strict=False)):
        out.append(("MISSING_CANDLES", SourceStatus.INVALID))
    run = 1
    for a, b in zip(rows, rows[1:], strict=False):
        run = run + 1 if (a.open, a.high, a.low, a.close) == (b.open, b.high, b.low, b.close) else 1
        if run == FROZEN_RUN:
            out.append(("FROZEN_PRICE", SourceStatus.INVALID))
            break
    return out


def quality_flags(rows: Sequence[Candle]) -> list[str]:
    """Nến lạ: vẫn phân tích được nhưng phải nói ra."""
    out = []
    ranges = [float(c.high) - float(c.low) for c in rows]
    if max(ranges[-EXTREME_BARS:]) >= EXTREME_RANGE * median(ranges):
        out.append("EXTREME_BAR")
    if any(CandleFlag.ZERO_VOLUME in c.flags for c in rows):
        out.append("ZERO_VOLUME")
    return out


def input_hash(rows: Sequence[Candle]) -> str:
    h = hashlib.sha256()
    for c in rows:
        h.update(f"{c.open_time.isoformat()}|{c.revision}|{c.open}|{c.high}|{c.low}|{c.close};"
                 .encode())
    return h.hexdigest()


def describe_input(rows: Sequence[Candle]) -> dict[str, Any]:
    if not rows:
        return {"bars": 0}
    return {"bars": len(rows), "first_open": rows[0].open_time.isoformat(),
            "last_open": rows[-1].open_time.isoformat(),
            "revised": sum(c.revision > 0 for c in rows), "hash": input_hash(rows)}


@dataclass(frozen=True)
class Trend:
    trend: str  # UP | DOWN | FLAT
    ema20: float
    ema50: float
    slope: float
    atrs: list[float]


def trend_of(rows: Sequence[Candle]) -> Trend:
    """Cùng một luật cho mọi khung."""
    closes = [float(c.close) for c in rows]
    atrs = [x for x in atr([float(c.high) for c in rows], [float(c.low) for c in rows], closes)
            if x is not None]
    e20, e50 = ema(closes, 20)[-1], ema(closes, 50)
    now50, close = e50[-1], closes[-1]
    slope = (now50 - e50[-1 - SLOPE_BARS]) / atrs[-1]
    trend = "FLAT"
    if e20 > now50 and close > now50 and slope > SLOPE_MIN_ATR:
        trend = "UP"
    elif e20 < now50 and close < now50 and slope < -SLOPE_MIN_ATR:
        trend = "DOWN"
    return Trend(trend, e20, now50, slope, atrs)


def closed_by(rows: Sequence[Candle], as_of: datetime) -> Sequence[Candle]:
    return [c for c in rows if c.close_time <= as_of][-WINDOW:]


def higher_context(rows: Sequence[Candle], tf: Timeframe, as_of: datetime) -> dict[str, Any]:
    """Xu hướng khung lớn tại ``as_of``. Phải có đúng nến vừa đóng gần nhất; chưa có thì là chưa
    biết, không dùng tạm nến trước (sẽ chạy lại ngay khi nến đó về)."""
    out: dict[str, Any] = {"timeframe": tf.value,
                           "as_of": rows[-1].close_time.isoformat() if rows else None}
    if bad := problems(rows, tf, expected_open(as_of, tf)):
        return out | {"status": bad[0][1].value, "reasons": [code for code, _ in bad],
                      "trend": None, "ema20": None, "ema50": None}
    t = trend_of(rows)
    return out | {"status": SourceStatus.HEALTHY.value, "reasons": [], "trend": t.trend,
                  "ema20": round(t.ema20, 4), "ema50": round(t.ema50, 4)}


def alignment(trend: str, higher: Sequence[str | None]) -> str:
    """Xu hướng H1 so với các khung lớn (``None`` = chưa biết). Một khung ngược chiều là đủ để nói
    ngược; thiếu một khung thì không bao giờ nói thuận."""
    if trend == "FLAT":
        return "NO_TREND"
    if ("DOWN" if trend == "UP" else "UP") in higher:
        return "AGAINST"
    if None in higher:
        return "UNKNOWN"
    return "ALIGNED" if all(h == trend for h in higher) else "PARTIAL"


def analyze(rows: Sequence[Candle], higher: Mapping[Timeframe, Sequence[Candle]], *, symbol: str,
            now: datetime) -> AnalystOutput:
    """``rows``: nến H1 đã đóng, đã biết tại ``now``, cũ → mới. ``higher``: nến H4, D1 cũng vậy."""
    rows = rows[-WINDOW:]
    as_of = rows[-1].close_time if rows else now
    base: dict[str, Any] = {
        "analyst": ANALYST, "version": VERSION, "symbol": symbol, "timeframe": TIMEFRAME,
        "as_of": as_of, "computed_at": now, "expires_at": as_of + DELTAS[TIMEFRAME] + GRACE,
        "input": describe_input(rows),
    }
    if bad := problems(rows, TIMEFRAME, expected_open(now - GRACE, TIMEFRAME)):
        return AnalystOutput(**base, status=bad[0][1], data_quality=0,
                             drivers=tuple(code for code, _ in bad))

    closes = [float(c.close) for c in rows]
    t = trend_of(rows)
    a, close, r = t.atrs[-1], closes[-1], rsi(closes)[-1]
    vol_ratio = a / median(t.atrs)

    big = {tf: closed_by(higher.get(tf, ()), as_of) for tf in HIGHER}
    base["input"] |= {"higher": {tf.value: describe_input(c) for tf, c in big.items()}}
    context = [higher_context(c, tf, as_of) for tf, c in big.items()]
    align = alignment(t.trend, [c["trend"] for c in context])

    swings = find_swings(rows)
    levels = cluster_levels([s.price for s in swings], LEVEL_TOL_ATR * a, LEVEL_MAX_WIDTH_ATR * a)
    below = [v for v in levels if v["high"] < close]
    above = [v for v in levels if v["low"] > close]

    def near(level: dict[str, Any] | None, edge: str) -> dict[str, Any] | None:
        return level and level | {"distance_atr": round(abs(close - level[edge]) / a, 2)}

    risk, quality = [], quality_flags(rows)
    if vol_ratio >= HIGH_VOL_RATIO:
        risk.append("HIGH_VOLATILITY")
    if any(c["trend"] is None for c in context):
        quality.append("HIGHER_TF_UNKNOWN")

    shape = structure(swings)
    drivers = [f"TREND_{t.trend}", f"STRUCTURE_{shape}", f"HIGHER_TF_{align}"]
    if r >= RSI_HIGH:
        drivers.append("RSI_OVERBOUGHT")
    elif r <= RSI_LOW:
        drivers.append("RSI_OVERSOLD")
    return AnalystOutput(
        **base, status=SourceStatus.HEALTHY, data_quality=0.5 if quality else 1.0,
        drivers=tuple(drivers), risk_flags=tuple(risk), quality_flags=tuple(quality),
        features={
            "close": close, "trend": t.trend, "structure": shape, "alignment": align,
            "higher": context, "ema20": round(t.ema20, 4), "ema50": round(t.ema50, 4),
            "ema50_slope_atr": round(t.slope, 3),
            "rsi14": round(r, 2), "atr14": round(a, 4), "atr_pct": round(a / close * 100, 4),
            "vol_ratio": round(vol_ratio, 3),
            "support": near(below[-1] if below else None, "high"),
            "resistance": near(above[0] if above else None, "low"),
            "swings": [{"kind": s.kind, "open_time": s.open_time.isoformat(), "price": s.price}
                       for s in swings[-6:]],
        })


def technical_handler(store: CandleStore) -> Handler:
    # Nến khung lớn về sau nến H1 cùng giờ vài giây → cũng là lý do chạy lại; kết quả cuối đủ cả ba.
    subjects = {f"{MARKET_ENV.value}:{s}:{tf.value}": s
                for s in SYMBOLS for tf in (TIMEFRAME, *HIGHER)}

    def run(event: Event, now: datetime) -> dict[str, Any]:
        symbol = subjects[event.subject]

        def read(tf: Timeframe, limit: int) -> Sequence[Candle]:
            return store.read(Series(MARKET_ENV, symbol, tf), as_of=now, limit=limit)
        # +1: nến khung lớn có thể về trước nến H1 cùng giờ, khi đó nó bị bỏ ra (đóng sau as_of).
        return analyze(read(TIMEFRAME, WINDOW), {tf: read(tf, WINDOW + 1) for tf in HIGHER},
                       symbol=symbol, now=now).model_dump(mode="json")

    return Handler(ANALYST, VERSION, lambda e: e.event_type is EventType.CANDLE_CLOSED
                   and e.subject in subjects, run, latest_only=True, deadline=timedelta(seconds=15))
