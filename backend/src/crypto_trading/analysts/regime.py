"""Trạng thái thị trường bản luật trên nến H1 (REG-01): có xu hướng, đi ngang, biến động cao.
Thiết kế, số đo: ``docs/thiet-ke/06-trang-thai-thi-truong.md``.

Chỉ mô tả đoạn giá **vừa qua**. Đo trên 2 năm nến thật: nhãn ``TREND`` không cho biết giá sẽ đi
tiếp hay quay đầu. **Không** ra tín hiệu mua/bán. Đổi bất kỳ số nào → tăng ``VERSION``.

Nguồn: gold_trading@72b7dd2 ``analysts/regime.py``. Khác: có vùng đệm giữa hai ngưỡng để nhãn không
nhảy qua lại; chỉ nói hướng khi đủ rõ và theo dõi riêng hướng đã giữ bao lâu; chưa có ``RISK_OFF``
(chưa có bản phân tích vĩ mô) và chưa có bảng trọng số.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from crypto_trading.analysts.indicators import adx, atr
from crypto_trading.analysts.technical import describe_input, problems, quality_flags
from crypto_trading.common.enums import SourceStatus, Timeframe
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.contracts.candle import DELTAS, Candle
from crypto_trading.ingestion.candle_feed import GRACE, MARKET_ENV, SYMBOLS, expected_open
from crypto_trading.ingestion.candles import Series
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.storage.candles import CandleStore

ANALYST, VERSION = "REGIME", "regime-2"
TIMEFRAME = Timeframe.H1  # DEC-03
PERIOD = 14
#: Vào nhãn ở số đầu, chỉ ra khi qua số sau. Ở giữa: giữ nhãn đang có.
ADX_TREND, ADX_RANGE = 25.0, 20.0
VOL_HIGH, VOL_CALM = 2.0, 1.8
VOL_NEAR = 2.2
#: Hai phía phải lệch nhau chừng này (DX) thì mới nói hướng; giữ hướng tới khi hai đường cắt nhau.
DX_CLEAR = 20.0
BASELINE = 500  # số ATR để lấy trung vị (~21 ngày)
SCAN = 240  # số nến cuối được gán nhãn lại (10 ngày)
MAX_RUN = 168  # nhìn lại tối đa 7 ngày để biết trạng thái có từ khi nào
#: ATR đầu tiên nằm ở chỉ số ``PERIOD``; nến đầu của ``SCAN`` đã có đủ ``BASELINE`` ATR.
WINDOW = PERIOD + BASELINE - 1 + SCAN


def classify(adxs: Sequence[float | None], ratios: Sequence[float | None]) -> list[str | None]:
    """Nhãn từng nến, chỉ dùng số tới nến đó. Biến động cao xét trước xu hướng. Chưa đủ dữ liệu →
    ``None``. Lúc khởi đầu chưa có nhãn cũ thì coi là không có xu hướng, không biến động cao."""
    out: list[str | None] = []
    trending = wild = False
    for a, v in zip(adxs, ratios, strict=True):
        if a is not None:
            trending = a >= ADX_TREND or (trending and a > ADX_RANGE)
        if v is not None:
            wild = v >= VOL_HIGH or (wild and v >= VOL_CALM)
        known = a is not None and v is not None
        out.append(("HIGH_VOL" if wild else "TREND" if trending else "RANGE") if known else None)
    return out


def directions(plus: Sequence[float | None], minus: Sequence[float | None]) -> list[str | None]:
    """Hướng giá từng nến, chỉ dùng số tới nến đó. ADX là số trễ: ngay sau khi giá quay đầu, hai
    phía gần bằng nhau mà nhãn vẫn là xu hướng. Lúc đó ``None`` = chưa rõ, không chọn bừa."""
    out: list[str | None] = []
    way = None
    for p, m in zip(plus, minus, strict=True):
        if p is not None and m is not None:
            now = "UP" if p > m else "DOWN" if m > p else None
            if now != way:
                way = None
            if p + m > 0 and 100 * abs(p - m) / (p + m) >= DX_CLEAR:
                way = now
        out.append(way)
    return out


def last_run(values: Sequence[Any]) -> int:
    """Số phần tử cuối liền nhau có cùng giá trị."""
    n = 1
    while n < len(values) and values[-1 - n] == values[-1]:
        n += 1
    return n


def analyze(rows: Sequence[Candle], *, symbol: str, now: datetime) -> AnalystOutput:
    """``rows``: nến H1 đã đóng, đã biết tại ``now``, cũ → mới."""
    rows = rows[-WINDOW:]
    as_of = rows[-1].close_time if rows else now
    base: dict[str, Any] = {
        "analyst": ANALYST, "version": VERSION, "symbol": symbol, "timeframe": TIMEFRAME,
        "as_of": as_of, "computed_at": now, "expires_at": as_of + DELTAS[TIMEFRAME] + GRACE,
        "input": describe_input(rows),
    }
    if bad := problems(rows, TIMEFRAME, expected_open(now - GRACE, TIMEFRAME), WINDOW):
        return AnalystOutput(**base, status=bad[0][1], data_quality=0,
                             drivers=tuple(code for code, _ in bad))

    hlc = [[float(getattr(c, k)) for c in rows] for k in ("high", "low", "close")]
    atrs, (adxs, plus, minus) = atr(*hlc, PERIOD), adx(*hlc, PERIOD)
    first = WINDOW - SCAN
    ratios = [None if i < first else atrs[i] / median(atrs[i - BASELINE + 1:i + 1])
              for i in range(WINDOW)]
    labels = classify(adxs, ratios)[first:]
    ways = directions(plus, minus)[first:]

    def since(run: int) -> str | None:
        """Lúc biết trạng thái này: giờ đóng của nến đầu tiên. Quá ``MAX_RUN`` → không rõ."""
        return rows[-run].close_time.isoformat() if run < MAX_RUN else None

    regime, a, v = labels[-1], adxs[-1], ratios[-1]
    run = last_run(labels)
    direction = ways[-1] if regime == "TREND" else None
    # Hướng có thể đã lật trong khi nhãn vẫn là TREND, nên đếm riêng.
    held = last_run(list(zip(labels, ways, strict=True))) if direction else None
    near = ADX_RANGE < a < ADX_TREND or VOL_CALM <= v < VOL_NEAR

    drivers = [f"REGIME_{regime}"]
    if regime == "TREND":
        drivers.append(f"DIRECTION_{direction or 'UNCLEAR'}")
    if run == 1:
        drivers.append("REGIME_CHANGED")
    if near:
        drivers.append("NEAR_THRESHOLD")
    quality = quality_flags(rows)
    close = hlc[2][-1]
    return AnalystOutput(
        **base, status=SourceStatus.HEALTHY, data_quality=0.5 if quality else 1.0,
        drivers=tuple(drivers), quality_flags=tuple(quality),
        risk_flags=("HIGH_VOLATILITY",) if regime == "HIGH_VOL" else (),
        features={
            "close": close, "regime": regime, "direction": direction, "near_threshold": near,
            "bars_in_regime": min(run, MAX_RUN), "regime_since": since(run),
            "previous_regime": labels[-1 - run] if run < MAX_RUN else None,
            "bars_in_direction": held and min(held, MAX_RUN),
            "direction_since": held and since(held),
            "adx14": round(a, 2), "plus_di": round(plus[-1], 2), "minus_di": round(minus[-1], 2),
            "atr14": round(atrs[-1], 4), "atr_pct": round(atrs[-1] / close * 100, 4),
            "vol_ratio": round(v, 3),
        })


def regime_handler(store: CandleStore) -> Handler:
    subjects = {f"{MARKET_ENV.value}:{s}:{TIMEFRAME.value}": s for s in SYMBOLS}

    def run(event: Event, now: datetime) -> dict[str, Any]:
        symbol = subjects[event.subject]
        rows = store.read(Series(MARKET_ENV, symbol, TIMEFRAME), as_of=now, limit=WINDOW)
        return analyze(rows, symbol=symbol, now=now).model_dump(mode="json")

    return Handler(ANALYST, VERSION, lambda e: e.event_type is EventType.CANDLE_CLOSED
                   and e.subject in subjects, run, latest_only=True, deadline=timedelta(seconds=15))
