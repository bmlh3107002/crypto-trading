"""Funding, open interest, long/short (ING-08, ING-09; case 1-C16). Nguồn: MAINNET công khai.

Năm nhóm, mỗi nhóm một endpoint. Đo thật 2026-12-22:

- Funding: lấy lại được ≥ 2 năm. Giờ thu phí lệch vài ms so với giờ tròn → đưa về giờ tròn (lệch
  quá ``FUNDING_JITTER`` thì không nhận).
- Bốn nhóm ``/futures/data``: sàn **chỉ cho lấy lại 30 ngày** → tắt máy quá 30 ngày là mất hẳn.
  ``timestamp`` của chúng là **cuối** giờ thống kê.
- Tỷ lệ mua / bán chủ động **không lưu riêng**: trùng ``taker_buy_volume`` của nến, mà endpoint đó
  lại ghi mốc **đầu** giờ — dùng lẫn sẽ lệch một giờ.

Không nội suy. Giờ thiếu thử lấy lại mỗi giờ; sàn không có thì vẫn báo thiếu.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum, unique
from typing import Any, Protocol

from crypto_trading.common.enums import BinanceEnv, Metric, SourceStatus
from crypto_trading.common.time import EPOCH, Clock, from_epoch_ms, to_epoch_ms, utcnow
from crypto_trading.storage.metrics import MetricStore, Written

log = logging.getLogger("crypto_trading.positioning")

HOUR = timedelta(hours=1)
FUNDING_JITTER = timedelta(minutes=1)
FUNDING_HISTORY = timedelta(days=730)
#: Sàn cho 30 ngày; bớt lại để không bị từ chối vì chạm mép.
STATS_HISTORY = timedelta(days=29, hours=12)
RECHECK = 3
SETTLE = timedelta(minutes=1)
POLL = timedelta(minutes=1)
#: Quá chừng này sau mốc mà chưa có số → STALE.
GRACE = timedelta(minutes=30)
GAP_RETRY = timedelta(hours=1)
BASE_RETRY, MAX_RETRY = timedelta(minutes=1), timedelta(minutes=15)
TICK = 15.0
#: Lịch sử nạp lần đầu: chỉ cho dùng sau mốc chừng này (không biết ngày xưa sàn công bố lúc nào;
#: 1 giờ là chắc chắn không nhìn trước với bot H1).
STATS_LAG = HOUR
FUNDING_LAG = FUNDING_JITTER


@unique
class Group(StrEnum):
    FUNDING = "FUNDING"
    OPEN_INTEREST = "OPEN_INTEREST"
    GLOBAL_ACCOUNT = "GLOBAL_ACCOUNT"
    TOP_ACCOUNT = "TOP_ACCOUNT"
    TOP_POSITION = "TOP_POSITION"


#: Số chính của mỗi nhóm: dùng để xét mới / thiếu.
PRIMARY = {
    Group.FUNDING: Metric.FUNDING_RATE,
    Group.OPEN_INTEREST: Metric.OPEN_INTEREST,
    Group.GLOBAL_ACCOUNT: Metric.GLOBAL_LONG_ACCOUNT,
    Group.TOP_ACCOUNT: Metric.TOP_LONG_ACCOUNT,
    Group.TOP_POSITION: Metric.TOP_LONG_POSITION,
}


class PositioningSource(Protocol):
    def sync_time(self) -> int | None: ...
    def funding_info(self) -> list[Any]: ...
    def funding_rates(self, symbol: str, *, start_ms: int, end_ms: int,
                      limit: int) -> list[Any]: ...
    def futures_stats(self, kind: str, symbol: str, *, start_ms: int, end_ms: int,
                      limit: int) -> list[Any]: ...


class PositioningError(RuntimeError):
    """Mang mã ngắn."""


Row = tuple[datetime, dict[Metric, Decimal]]


def _num(v: Any, lo: str | None = "0") -> Decimal:
    if not isinstance(v, str):
        raise ValueError("BAD_NUMBER")
    try:
        d = Decimal(v)
    except InvalidOperation:
        raise ValueError("BAD_NUMBER") from None
    if not d.is_finite() or (lo is not None and d <= Decimal(lo)):
        raise ValueError("BAD_NUMBER")
    return d


def parse_row(group: Group, symbol: str, r: Any) -> Row:
    """Một dòng của sàn → (mốc, các số). Sai → ``ValueError`` mang mã lý do."""
    if not isinstance(r, dict) or r.get("symbol") != symbol:
        raise ValueError("BAD_SHAPE")
    try:
        raw = from_epoch_ms(r["fundingTime" if group is Group.FUNDING else "timestamp"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("BAD_TIME") from None
    at = EPOCH + ((raw - EPOCH) // HOUR) * HOUR
    if raw - at > (FUNDING_JITTER if group is Group.FUNDING else timedelta(0)):
        raise ValueError("BAD_TIME")
    try:
        if group is Group.FUNDING:
            if r["rateType"] != "Regular":
                raise ValueError("SPECIAL_RATE")
            return at, {Metric.FUNDING_RATE: _num(r["fundingRate"], None),
                        Metric.FUNDING_MARK_PRICE: _num(r["markPrice"])}
        if group is Group.OPEN_INTEREST:
            return at, {Metric.OPEN_INTEREST: _num(r["sumOpenInterest"]),
                        Metric.OPEN_INTEREST_VALUE: _num(r["sumOpenInterestValue"])}
        long, short = _num(r["longAccount"]), _num(r["shortAccount"])
        ratio = _num(r["longShortRatio"])
    except KeyError:
        raise ValueError("BAD_SHAPE") from None
    # Kiểm chéo ba số: tài liệu Binance mô tả lẫn tên trường → không tin tên, tin phép tính.
    if abs(long + short - 1) > Decimal("0.001") \
            or abs(long / short - ratio) > ratio * Decimal("0.01"):
        raise ValueError("RATIO_MISMATCH")
    return at, {PRIMARY[group]: long}


def parse_rows(group: Group, symbol: str, rows: list[Any],
               now: datetime) -> tuple[list[Row], dict[str, int]]:
    """Dòng hợp lệ (mốc ≤ ``now`` giờ sàn), cũ → mới; và số dòng bị loại theo lý do. Hai dòng cùng
    mốc khác số → loại cả hai."""
    good: dict[datetime, dict[Metric, Decimal]] = {}
    bad: dict[str, int] = {}
    conflict: set[datetime] = set()

    def reject(code: str) -> None:
        bad[code] = bad.get(code, 0) + 1
    for r in rows:
        try:
            at, values = parse_row(group, symbol, r)
        except ValueError as e:
            reject(str(e))
            continue
        if at > now:
            reject("IN_FUTURE")
        elif at in good and good[at] != values:
            conflict.add(at)
        else:
            good[at] = values
    for _ in conflict:
        reject("CONFLICTING_DUPLICATE")
    return [(t, good[t]) for t in sorted(good) if t not in conflict], bad


@dataclass(frozen=True)
class GroupState:
    last_at: datetime | None = None
    missing: int = 0
    checked_at: datetime | None = None
    error: str | None = None


@dataclass(frozen=True)
class GroupView:
    group: Group
    status: SourceStatus
    last_at: datetime | None
    missing: int
    error: str | None


class PositioningFeed:
    def __init__(self, source: PositioningSource, store: MetricStore, env: BinanceEnv,
                 symbols: tuple[str, ...], *, clock: Clock = utcnow,
                 close: Callable[[], None] | None = None) -> None:
        self._source, self._store, self._env = source, store, env
        self._clock, self._close = clock, close
        self._lock = threading.Lock()
        self._states = {(s, g): GroupState() for s in symbols for g in Group}
        #: Chu kỳ funding từng cặp, đọc từ sàn (không giả định 8 giờ).
        self.intervals: dict[str, timedelta] = {}
        self._info_at: datetime | None = None
        self._loaded = False
        self._failures = 0
        self._retry_at: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # --- mốc mong đợi ---------------------------------------------------------------------------

    def _step(self, symbol: str, group: Group) -> timedelta | None:
        return self.intervals.get(symbol) if group is Group.FUNDING else HOUR

    def expected(self, symbol: str, group: Group, now: datetime) -> datetime | None:
        """Mốc gần nhất lẽ ra đã có tại ``now``; ``None`` = chưa biết chu kỳ funding."""
        d = self._step(symbol, group)
        return EPOCH + ((now - EPOCH) // d) * d if d is not None else None

    def views(self, symbol: str) -> list[GroupView]:
        now, out = self._clock(), []
        with self._lock:
            states = dict(self._states)
        for (s, g), st in states.items():
            if s != symbol:
                continue
            due = self.expected(s, g, now - GRACE)
            if st.last_at is None:
                status = SourceStatus.MISSING
            elif due is None or st.last_at < due:
                status = SourceStatus.STALE
            else:
                status = SourceStatus.INVALID if st.missing else SourceStatus.HEALTHY
            out.append(GroupView(g, status, st.last_at, st.missing, st.error))
        return out

    # --- nạp ------------------------------------------------------------------------------------

    def _set(self, key: tuple[str, Group], **kw: Any) -> None:
        with self._lock:
            self._states[key] = replace(self._states[key], **kw)

    @staticmethod
    def _oldest(group: Group, now: datetime) -> datetime:
        """Mốc cũ nhất còn lấy lại được từ sàn."""
        t = now - (FUNDING_HISTORY if group is Group.FUNDING else STATS_HISTORY)
        return EPOCH + ((t - EPOCH) // HOUR + 1) * HOUR

    def _gaps(self, group: Group, times: list[datetime], now: datetime) -> list[datetime]:
        """Mốc thiếu **còn lấy lại được** (thiếu cũ hơn thì mất hẳn: không báo mãi, vì dữ liệu
        gần đây vẫn dùng được; chỗ trống vẫn trống trong DB). Funding: khoảng cách lớn hơn 8
        giờ (chu kỳ dài nhất của Binance) mới chắc chắn là thiếu; chu kỳ rút ngắn thì không suy
        ra được."""
        d = timedelta(hours=8) if group is Group.FUNDING else HOUR
        out: list[datetime] = []
        for a, b in zip(times, times[1:], strict=False):
            t = a + d
            while t < b:
                out.append(t)
                t += d
        oldest = self._oldest(group, now)
        return [t for t in out if t >= oldest]

    def _due(self, key: tuple[str, Group], now: datetime) -> bool:
        st = self._states[key]
        if st.checked_at is None or st.last_at is None:
            return True
        due = self.expected(*key, now - SETTLE)
        if due is None or st.last_at < due:
            return now - st.checked_at >= POLL
        return st.missing > 0 and now - st.checked_at >= GAP_RETRY

    def _fetch(self, group: Group, symbol: str, start: datetime, end: datetime) -> list[Any]:
        limit = 1000 if group is Group.FUNDING else 500
        rows: list[Any] = []
        while start <= end:
            kw = {"start_ms": to_epoch_ms(start), "limit": limit}
            if group is Group.FUNDING:
                page = self._source.funding_rates(symbol, end_ms=to_epoch_ms(end), **kw)
            else:
                stop = min(end, start + (limit - 1) * HOUR)
                page = self._source.futures_stats(group.value, symbol, end_ms=to_epoch_ms(stop),
                                                  **kw)
                rows += page
                start = stop + HOUR
                continue
            rows += page
            if len(page) < limit:
                break
            last = from_epoch_ms(page[-1]["fundingTime"])
            if last < start:
                raise PositioningError("NO_PROGRESS")
            start = last + timedelta(milliseconds=1)
        return rows

    def _sync(self, key: tuple[str, Group], now: datetime) -> None:
        symbol, group = key
        metric = PRIMARY[group]
        times = self._store.times(self._env, symbol, metric)
        first = not times
        oldest = self._oldest(group, now)
        if first:
            start = oldest
        else:
            # Lùi về mốc thiếu sớm nhất còn lấy lại được; luôn xem lại vài mốc cuối (sàn sửa số).
            step = self._step(symbol, group) or timedelta(hours=8)
            start = max(min([times[-1] - (RECHECK - 1) * step, *self._gaps(group, times, now)]),
                        oldest)
        rows, bad = parse_rows(group, symbol, self._fetch(group, symbol, start, now), now)
        w: Written = self._store.write(
            self._env, symbol, rows, ingested_at=self._clock(),
            backfill_lag=(FUNDING_LAG if group is Group.FUNDING else STATS_LAG) if first else None)
        times = self._store.times(self._env, symbol, metric)
        gaps = len(self._gaps(group, times, now))
        error = ",".join(f"{k}×{v}" for k, v in sorted(bad.items())) or None
        self._set(key, last_at=times[-1] if times else None, missing=gaps,
                  checked_at=self._clock(), error=error)
        if w.accepted or w.revised or bad:
            log.log(logging.WARNING if bad or w.revised else logging.INFO, "nạp vị thế", extra={
                "symbol": symbol, "group": group.value, "accepted": w.accepted,
                "revised": w.revised, "gaps": gaps, "error": error,
                "last_at": str(times[-1]) if times else None})

    def _refresh_info(self, now: datetime) -> None:
        if self._info_at is not None and now - self._info_at < HOUR:
            return
        wanted = {s for s, _ in self._states}
        found: dict[str, timedelta] = {}
        for x in self._source.funding_info():
            if isinstance(x, dict) and x.get("symbol") in wanted:
                h = x.get("fundingIntervalHours")
                if isinstance(h, bool) or h not in (1, 2, 4, 8):
                    raise PositioningError("BAD_FUNDING_INTERVAL")
                found[x["symbol"]] = timedelta(hours=h)
        if set(found) != wanted:
            raise PositioningError("FUNDING_INTERVAL_UNKNOWN")
        for s, d in found.items():
            if self.intervals.get(s, d) != d:
                log.warning("sàn đổi chu kỳ funding", extra={"symbol": s, "hours": d // HOUR})
        self.intervals, self._info_at = found, now

    def run_due(self) -> int:
        """Nạp các nhóm đến hạn; trả số nhóm đã nạp. Không ném lỗi."""
        now = self._clock()
        if self._retry_at is not None and now < self._retry_at:
            return 0
        done, current = 0, None
        try:
            if not self._loaded:
                for (s, g) in self._states:
                    times = self._store.times(self._env, s, PRIMARY[g])
                    if times:
                        self._set((s, g), last_at=times[-1], missing=len(self._gaps(g, times, now)))
                self._loaded = True
            self._refresh_info(now)
            todo = [k for k in self._states if self._due(k, now)]
            if todo:
                ms = self._source.sync_time()  # chỉ nhận mốc ≤ giờ sàn
                if ms is None:
                    raise PositioningError("SERVER_TIME_UNKNOWN")
                server = from_epoch_ms(ms)
                for key in todo:
                    if self._stop.is_set():
                        return done
                    current = key
                    self._sync(key, server)
                    done += 1
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết
            self._failed(current, e)
            return done
        self._failures, self._retry_at = 0, None
        return done

    def _failed(self, key: tuple[str, Group] | None, e: Exception) -> None:
        from binance_gateway.errors import GatewayError

        code = str(e) if isinstance(e, GatewayError | PositioningError) else type(e).__name__
        self._failures += 1
        wait = min(BASE_RETRY * 2 ** min(self._failures - 1, 10), MAX_RETRY)
        self._retry_at = self._clock() + wait
        for k in (key,) if key is not None else tuple(self._states):
            self._set(k, error=code)
        log.warning("nạp vị thế lỗi", extra={"error": code, "retry_s": wait.total_seconds()})

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_due()
            self._stop.wait(TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-positioning", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if self._close is not None:
            self._close()
