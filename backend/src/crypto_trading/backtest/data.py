"""Đọc nến 1 phút và funding từ file zip của kho công khai Binance (BTE-01).

Sai bất cứ gì → ``DataError``, không tự sửa. Phút không có dòng nào để nguyên là **thiếu**: không
nội suy; giá của nó là ``nan`` và không bao giờ chạm SL hay cho vào lệnh.
"""

from __future__ import annotations

import io
import re
import zipfile
from array import array
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from math import inf, nan
from pathlib import Path

from crypto_trading.common.enums import BinanceEnv, Timeframe
from crypto_trading.common.time import EPOCH
from crypto_trading.contracts.candle import Candle, CandleFlag

MINUTE = timedelta(minutes=1)
H4 = 240  # phút
HOUR_MS = 3_600_000
MISSING, QUIET, TRADED = 0, 1, 2
_NAME = re.compile(r"-(\d{4})-(\d{2})(?:-(\d{2}))?\.zip$")


class DataError(ValueError):
    """Dữ liệu không dùng được; thông điệp nêu file và chỗ sai."""


def minute_of(t: datetime) -> int:
    n, rest = divmod(t - EPOCH, MINUTE)
    if rest:
        raise ValueError("giờ phải tròn phút")
    return n


def time_of(minute: int) -> datetime:
    return EPOCH + minute * MINUTE


def period(path: Path) -> tuple[int, int]:
    """``[đầu, cuối)`` theo phút, đọc từ tên file tháng hoặc ngày."""
    m = _NAME.search(path.name)
    if m is None:
        raise DataError(f"tên file lạ: {path.name}")
    y, mo, d = int(m[1]), int(m[2]), int(m[3] or 1)
    a = datetime(y, mo, d, tzinfo=UTC)
    b = a + timedelta(days=1) if m[3] else datetime(y + mo // 12, mo % 12 + 1, 1, tzinfo=UTC)
    return minute_of(a), minute_of(b)


@dataclass(frozen=True)
class Minutes:
    """Mảng liền nhau từng phút. ``QUIET`` = có dòng dữ liệu nhưng không có giao dịch nào."""
    symbol: str
    start: int
    open: array
    high: array
    low: array
    close: array
    volume: array
    state: bytearray

    @property
    def end(self) -> int:
        return self.start + len(self.state)

    def last_price(self, minute: int) -> float:
        """Giá đóng gần nhất **trước** phút này."""
        for i in range(minute - self.start - 1, -1, -1):
            if self.state[i]:
                return self.close[i]
        raise DataError(f"{self.symbol}: chưa có giá nào trước phút {minute}")


def _rows(path: Path, prefix: str) -> list[list[str]]:
    if not path.name.startswith(prefix):
        raise DataError(f"{path.name} không phải file {prefix}")
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if len(names) != 1:
                raise DataError(f"{path.name}: có {len(names)} file bên trong")
            text = io.TextIOWrapper(z.open(names[0]), "ascii")  # đọc hết → zipfile tự kiểm CRC
            rows = [line.rstrip("\r\n").split(",") for line in text]
    except (zipfile.BadZipFile, UnicodeDecodeError) as e:
        raise DataError(f"{path.name}: file hỏng ({type(e).__name__})") from None
    # File cũ không có dòng tiêu đề, file mới có.
    return rows[1:] if rows and not rows[0][0].isdigit() else rows


def covers(paths: Sequence[Path]) -> tuple[int, int]:
    """``[đầu, cuối)`` mà các file liền nhau này phủ, theo tên file."""
    files = _chain(paths)
    return files[0][1], files[-1][2]


def _chain(paths: Sequence[Path]) -> list[tuple[Path, int, int]]:
    out = sorted(((p, *period(p)) for p in paths), key=lambda x: x[1])
    if not out:
        raise DataError("không có file nào")
    for (_, _, end), (p, start, _) in zip(out, out[1:], strict=False):
        if start != end:
            raise DataError(f"thiếu hoặc thừa file ngay trước {p.name}")
    return out


def load_minutes(paths: Sequence[Path], symbol: str) -> Minutes:
    files = _chain(paths)
    start, n = files[0][1], files[-1][2] - files[0][1]
    m = Minutes(symbol, start, array("d", [nan]) * n, array("d", [-inf]) * n,
                array("d", [inf]) * n, array("d", [nan]) * n, array("d", [0.0]) * n, bytearray(n))
    for path, a, b in files:
        last = a - 1
        for r in _rows(path, f"{symbol}-1m-"):
            try:
                t, rest = divmod(int(r[0]), 60_000)
                o, h, lo, c, v = map(float, r[1:6])
            except (ValueError, IndexError):
                raise DataError(f"{path.name}: dòng không đọc được {r[:6]}") from None
            if rest or not last < t < b:
                raise DataError(f"{path.name}: giờ sai, trùng hoặc lộn xộn ở {r[0]}")
            if not (0 < lo <= o <= h < inf and lo <= c <= h and 0 <= v < inf):
                raise DataError(f"{path.name}: giá sai ở {r[:6]}")
            last, i = t, t - start
            m.open[i], m.high[i], m.low[i], m.close[i], m.volume[i] = o, h, lo, c, v
            m.state[i] = TRADED if v > 0 else QUIET
    return m


def load_bars(path: Path, symbol: str, interval: str) -> dict[int, tuple[float, ...]]:
    """Một file nến 1 giờ hoặc 1 ngày: ``{phút mở: (mở, cao, thấp, đóng, giá trị giao dịch)}``."""
    step, (a, b), out = {"1h": 60, "1d": 1440}[interval], period(path), {}
    last = a - 1
    for r in _rows(path, f"{symbol}-{interval}-"):
        try:
            t, rest = divmod(int(r[0]), 60_000)
            o, h, lo, c, quote = map(float, (*r[1:5], r[7]))
        except (ValueError, IndexError):
            raise DataError(f"{path.name}: dòng không đọc được {r[:8]}") from None
        if rest or t % step or not last < t < b:
            raise DataError(f"{path.name}: giờ sai, trùng hoặc lộn xộn ở {r[0]}")
        if not (0 < lo <= o <= h < inf and lo <= c <= h and 0 <= quote < inf):
            raise DataError(f"{path.name}: giá sai ở {r[:8]}")
        last = t
        out[t] = (o, h, lo, c, quote)
    return out


def load_funding(paths: Sequence[Path], symbol: str) -> list[tuple[int, float]]:
    """``(phút thu, tỉ lệ)``. Sàn ghi giờ thu lệch vài mili-giây so với giờ tròn."""
    out: list[tuple[int, float]] = []
    for path, a, b in _chain(paths):
        for r in _rows(path, f"{symbol}-fundingRate-"):
            try:
                ms, rate = int(r[0]), float(r[2])
            except (ValueError, IndexError):
                raise DataError(f"{path.name}: dòng không đọc được {r}") from None
            t = (ms + 30_000) // 60_000
            if t % 60 or not a <= t < b or abs(rate) > 0.05 or (out and t <= out[-1][0]):
                raise DataError(f"{path.name}: funding sai ở {r}")
            out.append((t, rate))
    return out


def load_rates(paths: Sequence[Path], symbol: str) -> tuple[dict[int, Decimal], Counter[str]]:
    """Funding của một đồng bất kỳ (BTE-07): ``{giờ: tỉ lệ}`` và số dòng bất thường theo loại.

    Khác ``load_funding``: thiếu tháng thì để trống chỗ đó, và nhận mọi chu kỳ thu. Dòng lệch quá
    10 phút so với giờ tròn → bỏ; hai số khác nhau cho cùng một giờ → lấy số **thấp hơn**, tức bất
    lợi cho bên thu. Cả hai đều được đếm. Không đọc được, hoặc ngoài tháng của file → dừng."""
    out: dict[int, Decimal] = {}
    odd: Counter[str] = Counter()
    for path in sorted(paths):
        a, b = (x // 60 for x in period(path))
        for r in _rows(path, f"{symbol}-fundingRate-"):
            try:
                ms, x = int(r[0]), Decimal(r[2])
            except (ValueError, IndexError, InvalidOperation):
                raise DataError(f"{path.name}: dòng không đọc được {r}") from None
            hour = (ms + HOUR_MS // 2) // HOUR_MS
            if not a <= hour <= b or not x.is_finite() or abs(x) >= 1:
                raise DataError(f"{path.name}: funding sai ở {r}")
            if abs(ms - hour * HOUR_MS) > 600_000:
                odd["lệch giờ"] += 1
                continue
            if hour in out:
                odd["trùng, cùng số" if out[hour] == x else "trùng, khác số"] += 1
                x = min(x, out[hour])
            out[hour] = x
    return dict(sorted(out.items())), odd


def _exact(x: float) -> Decimal:
    """Số thực đọc từ chuỗi thập phân ngắn → đúng lại số thập phân đó."""
    return Decimal(repr(x))


def h4_candles(m: Minutes) -> list[Candle]:
    """Nến H4 ghép từ các phút **có mặt**; khung không có phút nào thì không có nến."""
    out = []
    for a in range(0, len(m.state), H4):  # file luôn trọn ngày nên phút đầu luôn đúng khung
        b = a + H4
        seen = [i for i in range(a, b) if m.state[i]]
        if not seen:
            continue
        t, volume = time_of(m.start + a), sum(m.volume[a:b])
        out.append(Candle(
            env=BinanceEnv.MAINNET, symbol=m.symbol, timeframe=Timeframe.H4, open_time=t,
            revision=0, open=_exact(m.open[seen[0]]), high=_exact(max(m.high[a:b])),
            low=_exact(min(m.low[a:b])), close=_exact(m.close[seen[-1]]),
            volume=_exact(round(volume, 3)), quote_volume=Decimal(0), trades=0,
            taker_buy_volume=Decimal(0), taker_buy_quote_volume=Decimal(0),
            ingested_at=t + H4 * MINUTE, available_at=t + H4 * MINUTE,
            flags=frozenset({CandleFlag.BACKFILL} | (
                set() if volume else {CandleFlag.ZERO_VOLUME}))))
    return out
