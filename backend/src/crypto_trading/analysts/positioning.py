"""Vị thế thị trường Futures (POS-01): open interest, long/short và funding đang khác thường ngày ra
sao. Thiết kế, số đo: ``docs/thiet-ke/08-vi-the.md``.

Chỉ mô tả 24 giờ **vừa qua** so với 28 ngày gần nhất. Đo trên 2 năm thật: không số nào ở đây cho
biết giá sẽ đi hướng nào. **Không** ra tín hiệu mua/bán. Đổi bất kỳ số nào → tăng ``VERSION``.

Ý tưởng: gold_trading@72b7dd2 ``analysts/positioning.py`` (so với lịch sử của chính nó, đủ lịch sử
mới nói). Khác: dữ liệu Binance mỗi giờ thay cho báo cáo COT mỗi tuần; dùng thứ hạng thay z-score;
không nêu giả thuyết đảo chiều vì số đo không ủng hộ.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from crypto_trading.common.enums import Metric, SourceStatus
from crypto_trading.common.time import EPOCH
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.ingestion.candle_feed import MARKET_ENV, SYMBOLS
from crypto_trading.ingestion.positioning import GRACE
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.storage.metrics import MetricStore, Point

ANALYST, VERSION = "POSITIONING", "positioning-1"
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
#: Bốn số theo giờ (mốc là cuối giờ) và funding (mỗi kỳ một số).
HOURLY = (Metric.OPEN_INTEREST, Metric.OPEN_INTEREST_VALUE, Metric.GLOBAL_LONG_ACCOUNT,
          Metric.TOP_LONG_POSITION)
USED = (*HOURLY, Metric.FUNDING_RATE)
WINDOW = 28 * 24  # số giờ để so (sàn chỉ cho lấy lại 30 ngày)
MIN_HOURS = 638  # 95 % của ``WINDOW``
RANK_HIGH, RANK_LOW = 0.9, 0.1
OI_MOVE, PRICE_MOVE = 3.0, 1.5  # % trong 24 giờ
#: Mức gốc của funding: 0,01 % mỗi 8 giờ. Giữa 0 và mức này là bình thường.
FUNDING_BASE = Decimal("0.0001")
FUNDING_HOURS = (1, 2, 4, 8)  # các chu kỳ Binance dùng


def rank(values: Sequence[Decimal]) -> float:
    """Phần các số còn lại thấp hơn số cuối (bằng nhau tính một nửa): 0 = thấp nhất, 1 = cao nhất.
    Dãy phẳng → 0,5."""
    last, rest = values[-1], values[:-1]
    return sum(1.0 if v < last else 0.5 if v == last else 0.0 for v in rest) / len(rest)


def level(r: float) -> str:
    return "HIGH" if r >= RANK_HIGH else "LOW" if r <= RANK_LOW else "NORMAL"


def move(pct: float, limit: float) -> str:
    return "UP" if pct >= limit else "DOWN" if pct <= -limit else "FLAT"


def describe_input(data: Mapping[Metric, Sequence[Point]], at: datetime | None,
                   hours: Sequence[datetime]) -> dict[str, Any]:
    """Chỉ những số đã dùng; chưa có giờ chung nào thì là mọi số được đưa vào."""
    pair, kept = {at, at and at - DAY}, set(hours)
    times = {Metric.OPEN_INTEREST: pair, Metric.OPEN_INTEREST_VALUE: pair,
             Metric.GLOBAL_LONG_ACCOUNT: kept, Metric.TOP_LONG_POSITION: kept} if at else {}
    used = [(m, p) for m in USED for p in data[m] if m not in times or p.at in times[m]]
    lines = (f"{m}|{p.at.isoformat()}|{p.revision}|{p.value}" for m, p in used)
    return {"hours": len(hours), "revised": sum(p.revision > 0 for _, p in used),
            "hash": hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]}


def analyze(data: Mapping[Metric, Sequence[Point]], *, symbol: str, now: datetime) -> AnalystOutput:
    """``data``: các số đã biết tại ``now`` của từng loại trong ``USED``, cũ → mới."""
    by = {m: {p.at: p for p in data[m]} for m in HOURLY}
    # Các nhóm về lệch nhau → chỉ xét giờ mới nhất mà cả bốn số đều có.
    common = set.intersection(*(set(v) for v in by.values()))
    funding = data[Metric.FUNDING_RATE]
    at = max(common, default=None)
    hours = [t for t in sorted(set(by[Metric.GLOBAL_LONG_ACCOUNT])
                               & set(by[Metric.TOP_LONG_POSITION]))
             if at and at - WINDOW * HOUR < t <= at]
    base: dict[str, Any] = {
        "analyst": ANALYST, "version": VERSION, "symbol": symbol, "as_of": at or now,
        "computed_at": now, "input": describe_input(data, at, hours)}
    bad: list[tuple[str, SourceStatus]] = []
    if at is None or not funding:
        bad.append(("NO_METRICS", SourceStatus.MISSING))
    if at is not None:
        if at < EPOCH + ((now - GRACE - EPOCH) // HOUR) * HOUR:
            bad.append(("METRICS_STALE", SourceStatus.STALE))
        if any(at - DAY not in by[m] for m in (Metric.OPEN_INTEREST, Metric.OPEN_INTEREST_VALUE)):
            bad.append(("DAY_AGO_MISSING", SourceStatus.INVALID))
        if len(hours) < MIN_HOURS:
            bad.append(("METRICS_HISTORY_SHORT", SourceStatus.INVALID))
    step = funding[-1].at - funding[-2].at if len(funding) > 1 else None
    if funding:
        # Chu kỳ suy từ hai kỳ cuối; không phải chu kỳ sàn dùng nghĩa là thiếu kỳ ở giữa.
        if step not in [h * HOUR for h in FUNDING_HOURS]:
            bad.append(("FUNDING_GAP", SourceStatus.INVALID))
        elif now >= funding[-1].at + step + GRACE:
            bad.append(("FUNDING_STALE", SourceStatus.STALE))
    if bad:
        return AnalystOutput(**base, expires_at=base["as_of"] + HOUR + GRACE, status=bad[0][1],
                             data_quality=0, drivers=tuple(code for code, _ in bad))

    def change(before: Decimal, after: Decimal) -> float:
        return round(float(after / before - 1) * 100, 4)

    oi, value = by[Metric.OPEN_INTEREST], by[Metric.OPEN_INTEREST_VALUE]
    # Giá sàn dùng để quy đổi open interest, cùng mốc giờ với open interest.
    price, before = (value[t].value / oi[t].value for t in (at, at - DAY))
    oi_change, price_change = change(oi[at - DAY].value, oi[at].value), change(before, price)
    oi_move, price_move = move(oi_change, OI_MOVE), move(price_change, PRICE_MOVE)
    ranks = {m: rank([by[m][t].value for t in hours])
             for m in (Metric.GLOBAL_LONG_ACCOUNT, Metric.TOP_LONG_POSITION)}
    everyone, top = (ranks[m] for m in ranks)
    rate = funding[-1].value
    per_8h = rate * (8 * HOUR // step)
    pays = "NEGATIVE" if rate < 0 else "HIGH" if per_8h > FUNDING_BASE else "NORMAL"

    drivers = [f"OI_{oi_move}", f"PRICE_{price_move}", f"FUNDING_{pays}"]
    drivers += [f"{name}_{level(r)}" for name, r in (("GLOBAL_LONG", everyone), ("TOP_LONG", top))
                if level(r) != "NORMAL"]
    quality = ("HOURS_MISSING",) if len(hours) < WINDOW else ()
    return AnalystOutput(
        **base, status=SourceStatus.HEALTHY, data_quality=0.5 if quality else 1.0,
        expires_at=min(at + HOUR, funding[-1].at + step) + GRACE,
        drivers=tuple(drivers), quality_flags=quality,
        risk_flags=("OI_UP_PRICE_DOWN",) if (oi_move, price_move) == ("UP", "DOWN") else (),
        features={
            "price": round(float(price), 4), "price_change_24h": price_change,
            "price_move": price_move,
            "open_interest": float(oi[at].value), "oi_change_24h": oi_change, "oi_move": oi_move,
            "global_long": float(by[Metric.GLOBAL_LONG_ACCOUNT][at].value),
            "global_long_rank": round(everyone, 4), "global_long_level": level(everyone),
            "top_long": float(by[Metric.TOP_LONG_POSITION][at].value),
            "top_long_rank": round(top, 4), "top_long_level": level(top),
            "funding_rate": float(rate), "funding_at": funding[-1].at.isoformat(),
            "funding_interval_hours": step // HOUR, "funding_8h": float(per_8h),
            "funding_level": pays,
        })


def positioning_handler(store: MetricStore) -> Handler:
    subjects = {f"{MARKET_ENV.value}:{s}:{m.value}": s for s in SYMBOLS for m in USED}
    #: Dư một ngày: nhóm về sớm có thể đi trước giờ chung.
    limits = {Metric.OPEN_INTEREST: 49, Metric.OPEN_INTEREST_VALUE: 49, Metric.FUNDING_RATE: 2}

    def run(event: Event, now: datetime) -> dict[str, Any]:
        symbol = subjects[event.subject]
        # Đọc tại lúc biết sự kiện, không phải ``now``: các nhóm được ghi lần lượt, dòng đang ghi dở
        # đúng lúc job chạy sẽ làm lần tính lại ra khác. Số về sau có sự kiện riêng → chạy lại.
        data = {m: store.read(MARKET_ENV, symbol, m, as_of=event.known_at,
                              limit=limits.get(m, WINDOW + 24)) for m in USED}
        return analyze(data, symbol=symbol, now=now).model_dump(mode="json")

    return Handler(ANALYST, VERSION, lambda e: e.event_type is EventType.METRIC_UPDATED
                   and e.subject in subjects, run, latest_only=True,
                   group=lambda e: subjects[e.subject], deadline=timedelta(seconds=15))
