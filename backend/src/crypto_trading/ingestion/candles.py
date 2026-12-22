"""Cửa nạp nến duy nhất (ING-02): dòng thô của Binance → nến hợp lệ / cách ly.

``plan_ingest`` là hàm thuần (không DB, không mạng); ``storage/candles.py`` gọi nó trong cùng
transaction với lúc đọc nến đang có.

1. Nến **chưa đóng** theo **giờ server Binance** (đo trước khi gọi klines) → bỏ qua (1-C01, 1-C11).
2. Sai cấu trúc / giá / khung → cách ly kèm lý do, không sửa giá trị (1-C05).
3. Cùng giờ, cùng giá trị → bỏ qua; khác giá trị trong cùng một lô → cách ly cả hai (1-C04).
4. Khác bản đã lưu → revision mới, ``available_at`` = lúc nhận (1-C03).

Nguồn: gold_trading@72b7dd2 ``ingestion/candles.py`` (khử trùng, revision, cách ly). Khác: Decimal
thay float; giờ server Binance thay giờ máy; bỏ lịch phiên (crypto 24/7); không gắn cờ GAP lúc nạp
(nến thiếu tính khi đọc — cờ ghi cứng sẽ sai sau khi vá).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from crypto_trading.common.enums import BinanceEnv, Timeframe
from crypto_trading.common.time import from_epoch_ms
from crypto_trading.contracts.candle import DELTAS, Candle, CandleFlag, is_aligned

_COLUMNS = 12
_ONE_MS = timedelta(milliseconds=1)


@dataclass(frozen=True)
class Series:
    env: BinanceEnv
    symbol: str
    timeframe: Timeframe


@dataclass(frozen=True)
class Quarantined:
    reason: str
    raw: Any

    def payload(self) -> dict[str, str]:
        """Dòng gốc ở dạng **chữ**: JSONB không nhận NaN hay ký tự NUL — một dòng hỏng không được
        làm hỏng cả lô."""
        return {"text": json.dumps(self.raw, default=str)[:2000]}

    def fingerprint(self, s: Series) -> str:
        body = json.dumps([s.env, s.symbol, s.timeframe, self.reason, self.payload()])
        return hashlib.sha256(body.encode()).hexdigest()


@dataclass
class IngestPlan:
    candles: list[Candle] = field(default_factory=list)
    quarantine: list[Quarantined] = field(default_factory=list)
    accepted: int = 0
    duplicates: int = 0
    revised: int = 0
    not_closed: int = 0


class _Bad(Exception):
    pass


def _decimal(v: Any) -> Decimal:
    # Binance trả chuỗi. Số JSON (float) là dấu hiệu đọc nhầm → không nhận.
    if not isinstance(v, str):
        raise _Bad("BAD_NUMBER")
    try:
        d = Decimal(v)
    except InvalidOperation:
        raise _Bad("BAD_NUMBER") from None
    if not d.is_finite():
        raise _Bad("BAD_NUMBER")
    return d


def _parse(row: Any, tf: Timeframe) -> tuple[datetime, dict[str, Any]]:
    """Dòng 12 cột của ``/fapi/v1/klines`` → (open_time, giá trị). Lỗi → ``_Bad(lý do)``."""
    if not isinstance(row, list) or len(row) != _COLUMNS:
        raise _Bad("BAD_SHAPE")
    try:
        open_time, close_time = from_epoch_ms(row[0]), from_epoch_ms(row[6])
    except (TypeError, ValueError):
        raise _Bad("BAD_TIME") from None
    if not is_aligned(open_time, tf):
        raise _Bad("MISALIGNED_TIME")
    if close_time != open_time + DELTAS[tf] - _ONE_MS:
        raise _Bad("BAD_CLOSE_TIME")
    o, h, lo, c = (_decimal(row[i]) for i in (1, 2, 3, 4))
    vol, qvol, tb, tbq = (_decimal(row[i]) for i in (5, 7, 9, 10))
    trades = row[8]
    if isinstance(trades, bool) or not isinstance(trades, int):
        raise _Bad("BAD_NUMBER")
    if min(o, h, lo, c) <= 0:
        raise _Bad("NON_POSITIVE_PRICE")
    if min(vol, qvol, tb, tbq) < 0 or trades < 0:
        raise _Bad("NEGATIVE_VOLUME")
    if h < max(o, c) or lo > min(o, c):
        raise _Bad("INVALID_OHLC")
    if tb > vol or tbq > qvol:
        raise _Bad("TAKER_EXCEEDS_VOLUME")
    return open_time, {
        "open": o, "high": h, "low": lo, "close": c, "volume": vol, "quote_volume": qvol,
        "trades": trades, "taker_buy_volume": tb, "taker_buy_quote_volume": tbq}


def _is_open_bar(row: Any, tf: Timeframe, server_time: datetime) -> bool:
    try:
        return from_epoch_ms(row[0]) + DELTAS[tf] > server_time
    except (TypeError, ValueError, IndexError, KeyError):
        return False  # không đọc được giờ → để ``_parse`` cách ly


def plan_ingest(rows: Iterable[Any], existing: Mapping[datetime, Candle], *, series: Series,
                server_time: datetime, ingested_at: datetime, backfill: bool) -> IngestPlan:
    """``existing``: bản mới nhất đang lưu theo ``open_time``. ``server_time``: giờ server Binance
    đo **trước** khi gọi klines, nên nến có ``close_time <= server_time`` chắc chắn đã đóng."""
    plan = IngestPlan()
    tf = series.timeframe
    groups: dict[datetime, list[tuple[Any, dict[str, Any]]]] = {}
    for row in rows:
        if _is_open_bar(row, tf, server_time):
            plan.not_closed += 1
            continue
        try:
            t, values = _parse(row, tf)
        except _Bad as e:
            plan.quarantine.append(Quarantined(str(e), row))
            continue
        groups.setdefault(t, []).append((row, values))
    for t in sorted(groups):
        items = groups[t]
        if any(v != items[0][1] for _, v in items[1:]):
            plan.quarantine += [Quarantined("CONFLICTING_DUPLICATE", r) for r, _ in items]
            continue
        plan.duplicates += len(items) - 1
        values = items[0][1]
        current = existing.get(t)
        if current is not None and all(getattr(current, k) == v for k, v in values.items()):
            plan.duplicates += 1
            continue
        close_time = t + DELTAS[tf]
        flags = set()
        # Giờ máy chậm hơn sàn → không để available_at sớm hơn lúc nến đóng.
        available_at = max(ingested_at, close_time)
        if current is not None:
            flags.add(CandleFlag.REVISED)
            plan.revised += 1
        else:
            plan.accepted += 1
            if backfill:
                flags.add(CandleFlag.BACKFILL)
                available_at = close_time
        if values["volume"] == 0:
            flags.add(CandleFlag.ZERO_VOLUME)
        plan.candles.append(Candle(
            env=series.env, symbol=series.symbol, timeframe=tf, open_time=t,
            revision=current.revision + 1 if current is not None else 0,
            ingested_at=ingested_at, available_at=available_at, flags=frozenset(flags), **values))
    return plan
