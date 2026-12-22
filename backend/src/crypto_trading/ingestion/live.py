"""Giá sống từ WebSocket công khai của MAINNET (ING-05, ING-07): mua / bán, mark price, nến đang
chạy.

- Chỉ giữ **giá trị mới nhất trong bộ nhớ**; không ghi DB, không dùng để ra quyết định theo nến —
  nến lưu trữ chỉ đi qua REST (``candle_feed``). Tin ``kline`` có ``x = true`` chỉ **đánh thức**
  vòng nạp REST; nến đóng vẫn phải chờ sàn chốt số (``candle_sync``).
- Trạng thái theo **giờ sự kiện của sàn** so với giờ hiện tại: luồng đứng, tin trễ, luồng nền chết
  hay giờ máy sai nhiều đều thành ``STALE``. Giá cũ vẫn trả kèm trạng thái, không giả là mới.
- Tin sai (thiếu trường, số lạ, bid ≥ ask, cặp không khớp, giờ lùi) bị bỏ, giữ giá trị trước.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from crypto_trading.common.enums import SourceStatus, Timeframe
from crypto_trading.common.time import Clock, from_epoch_ms, utcnow
from crypto_trading.contracts.candle import DELTAS, is_aligned
from crypto_trading.ingestion.spread_guard import SpreadGuard, WideSpread

#: Sàn gửi depth 2 lần/s, mark price 1 lần/s, kline 4 lần/s khi có giao dịch.
MAX_LAG = timedelta(seconds=10)


@dataclass(frozen=True)
class Quote:
    at: datetime
    bid: Decimal
    ask: Decimal

    @property
    def spread_bps(self) -> Decimal:
        """Chênh lệch mua/bán theo phần vạn của giá giữa."""
        return (self.ask - self.bid) / ((self.ask + self.bid) / 2) * 10_000


@dataclass(frozen=True)
class Mark:
    at: datetime
    mark: Decimal
    index: Decimal
    funding_rate: Decimal  # có thể âm
    next_funding_at: datetime


@dataclass(frozen=True)
class RunningBar:
    at: datetime
    timeframe: Timeframe
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


def _num(v: Any, *, signed: bool = False, zero: bool = False) -> Decimal:
    if not isinstance(v, str):
        raise ValueError("số phải là chuỗi")
    try:
        d = Decimal(v)
    except InvalidOperation:
        raise ValueError("số hỏng") from None
    if not d.is_finite() or (not signed and (d < 0 or (d == 0 and not zero))):
        raise ValueError("số ngoài miền")
    return d


def status_of(at: datetime | None, now: datetime) -> SourceStatus:
    if at is None:
        return SourceStatus.MISSING
    return SourceStatus.HEALTHY if abs(now - at) <= MAX_LAG else SourceStatus.STALE


class LivePrices:
    def __init__(self, symbols: tuple[str, ...], *, clock: Clock = utcnow,
                 on_bar_closed: Callable[[], None] | None = None,
                 on_quote: Callable[[str, Quote], None] | None = None) -> None:
        self.symbols = symbols
        self._clock, self._on_bar_closed, self._on_quote = clock, on_bar_closed, on_quote
        self._lock = threading.Lock()
        self._last: dict[tuple[str, str], Quote | Mark | RunningBar] = {}
        self._spreads = {s: SpreadGuard() for s in symbols}
        self.dropped = 0

    # --- nhận (luồng WebSocket) ---------------------------------------------------------------

    def handle(self, stream: str, data: dict[str, Any]) -> None:
        """Tin hỏng → ``ValueError``: ``MarketStream`` bỏ tin và tính luồng đó là im."""
        try:
            value, kind, closed = self._parse(stream, data)
        except (KeyError, TypeError, ValueError, IndexError):
            self.dropped += 1
            raise ValueError("tin không hợp lệ") from None
        key = (data["s"], kind)
        # Chỉ giá còn mới mới được tính vào chênh lệch (cổng chặn và thống kê).
        fresh = isinstance(value, Quote) and \
            status_of(value.at, self._clock()) is SourceStatus.HEALTHY
        with self._lock:
            old = self._last.get(key)
            if old is not None and value.at < old.at:
                return  # tin tới trễ, sai thứ tự
            self._last[key] = value
            if fresh:
                self._spreads[data["s"]].add(value.at, value.spread_bps)
        if closed and self._on_bar_closed is not None:
            self._on_bar_closed()
        if fresh and self._on_quote is not None:
            self._on_quote(data["s"], value)

    def _parse(self, stream: str, d: dict[str, Any]) -> tuple[Any, str, bool]:
        symbol, _, kind = stream.partition("@")
        if d["s"] != symbol.upper() or d["s"] not in self.symbols:
            raise ValueError("cặp không khớp")
        at = from_epoch_ms(d["E"])
        if kind.startswith("depth"):
            q = Quote(at, _num(d["b"][0][0]), _num(d["a"][0][0]))
            if q.bid >= q.ask:
                raise ValueError("bid ≥ ask")
            return q, "quote", False
        if kind.startswith("markPrice"):
            return Mark(at, _num(d["p"]), _num(d["i"]), _num(d["r"], signed=True),
                        from_epoch_ms(d["T"])), "mark", False
        k = d["k"]
        tf = Timeframe(k["i"])
        if kind != f"kline_{tf.value}" or k["s"] != d["s"] or not isinstance(k["x"], bool):
            raise ValueError("kline không khớp")
        b = RunningBar(at, tf, from_epoch_ms(k["t"]), _num(k["o"]), _num(k["h"]), _num(k["l"]),
                       _num(k["c"]), _num(k["v"], zero=True))
        if not is_aligned(b.open_time, tf) or b.high < max(b.open, b.close) \
                or b.low > min(b.open, b.close):
            raise ValueError("nến sai")
        return b, kind, k["x"]

    # --- đọc ------------------------------------------------------------------------------------

    def quote(self, symbol: str) -> tuple[Quote | None, SourceStatus]:
        return self._get(symbol, "quote")

    def wide_spread(self, symbol: str) -> WideSpread | None:
        """FAST-03. ``None`` = không giãn, **hoặc** chưa có giá: phải xem kèm ``quote``."""
        with self._lock:
            return self._spreads[symbol].read(self._clock())

    def mark(self, symbol: str) -> tuple[Mark | None, SourceStatus]:
        return self._get(symbol, "mark")

    def bar(self, symbol: str, tf: Timeframe) -> tuple[RunningBar | None, SourceStatus]:
        b, st = self._get(symbol, f"kline_{tf.value}")
        # Nến đã qua giờ đóng thì không còn là "đang chạy".
        if b is not None and self._clock() >= b.open_time + DELTAS[tf]:
            return None, SourceStatus.MISSING
        return b, st

    def _get(self, symbol: str, kind: str) -> tuple[Any, SourceStatus]:
        with self._lock:
            v = self._last.get((symbol, kind))
        return v, status_of(v.at if v is not None else None, self._clock())


class LiveFeed:
    """Hai kết nối WebSocket (``/public`` + ``/market``) đổ vào một ``LivePrices``."""

    def __init__(self, base_ws: str, prices: LivePrices, *,
                 on_ban: Callable[[], None] | None = None, **stream_kw: Any) -> None:
        from binance_gateway.stream import MarketStream

        names = [s.lower() for s in prices.symbols]
        self.prices = prices
        self.streams = (
            MarketStream(base_ws, "public", [f"{s}@depth5@500ms" for s in names], prices.handle,
                         on_ban=on_ban, **stream_kw),
            MarketStream(base_ws, "market",
                         [f"{s}@{k}" for s in names
                          for k in (*(f"kline_{tf.value}" for tf in Timeframe), "markPrice@1s")],
                         prices.handle, on_ban=on_ban, **stream_kw),
        )

    def start(self) -> None:
        for s in self.streams:
            s.start()

    def stop(self) -> None:
        for s in self.streams:
            s.stop()
