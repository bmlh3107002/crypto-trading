"""``ct-market verify --env MAINNET``: so **mọi** nến đang lưu với Binance (Gate GĐ1, điều kiện 2).

``ct-market sync`` chỉ hỏi lại ``RECHECK`` nến cuối. Lệnh này tải lại cả chuỗi, so từng nến, từng
số, từ nến đầu tiên trong kho tới nến cuối đã đóng.

- **Chỉ đọc:** không ghi, không vá, không sửa nến nào. Ngoại lệ duy nhất là 418 → HALT, như mọi
  client Binance khác. Endpoint công khai, không cần và không đọc khóa API.
- **Cột của sàn đọc bằng bảng riêng** (``COLUMNS``), không dùng lại phần nạp nến: nạp nhầm cột thì
  hai bên không được phép "khớp" với nhau.
- Lỗi mạng khác với lệch số: ghi "CHƯA KIỂM XONG", không ghi "KHÔNG ĐẠT".
- File này chạy được một mình trên bản đã cài mà chưa có nó (``deploy/README.md`` mục 8), nên chỉ
  dùng những phần đã có từ bản ``67636f0``.

Mã thoát: 0 khớp hết · 1 có chỗ không khớp hoặc chưa kiểm xong · 2 thiếu cấu hình.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from crypto_trading.common.enums import BinanceEnv, Timeframe
from crypto_trading.common.time import EPOCH, from_epoch_ms
from crypto_trading.contracts.candle import DELTAS, Candle, CandleFlag
from crypto_trading.ingestion.candle_feed import GRACE, SYMBOLS
from crypto_trading.ingestion.candle_sync import KlineSource, SyncError, fetch_range
from crypto_trading.ingestion.candles import Series
from crypto_trading.storage.candles import CandleStore

#: Tên cột trong kho → vị trí trong dòng 12 cột của ``GET /fapi/v1/klines``.
COLUMNS = {"open": 1, "high": 2, "low": 3, "close": 4, "volume": 5, "quote_volume": 7,
           "trades": 8, "taker_buy_volume": 9, "taker_buy_quote_volume": 10}
#: Nến đóng chưa đủ chừng này thì chưa xét: app có thể chưa kịp nhận.
SETTLED = timedelta(minutes=5)
#: Gate GĐ1 đòi 5 ngày liên tục.
WINDOW = timedelta(days=5)
VN = ZoneInfo("Asia/Ho_Chi_Minh")
SHOWN = 10
_ALWAYS = datetime(9999, 1, 1, tzinfo=UTC)

Values = dict[str, Decimal]


@dataclass(frozen=True)
class Report:
    series: Series
    #: Nến đầu trong kho; ``None`` = kho chưa có nến nào.
    first: datetime | None
    #: Nến cuối **phải** có tại lúc kiểm.
    last: datetime
    matched: int = 0
    #: Sàn có, kho không có.
    missing: tuple[datetime, ...] = ()
    #: Kho có, sàn không trả.
    extra: tuple[datetime, ...] = ()
    #: Cả hai bên đều không có.
    absent: tuple[datetime, ...] = ()
    #: Khác số: giờ mở nến, rồi (cột, số trong kho, số của sàn).
    different: tuple[tuple[datetime, tuple[tuple[str, Decimal, Decimal], ...]], ...] = ()
    #: Số dòng sàn trả mà không đọc được.
    unreadable: int = 0

    @property
    def expected(self) -> int:
        if self.first is None:
            return 0
        return max((self.last - self.first) // DELTAS[self.series.timeframe] + 1, 0)

    @property
    def ok(self) -> bool:
        return 0 < self.expected == self.matched and not self.unreadable


@dataclass(frozen=True)
class Arrival:
    """Nến H1 của ``WINDOW`` gần nhất tới kho nhanh hay chậm."""

    have: int
    expected: int
    #: (giờ mở nến, trễ bao lâu sau khi đóng), chậm nhất trước.
    delays: tuple[tuple[datetime, timedelta], ...]
    #: Nạp sẵn lúc cài: không biết tới lúc nào.
    backfilled: int
    #: Sàn sửa số sau khi app đã nhận.
    revised: int


def _exchange_values(row: Any) -> tuple[datetime, Values] | None:
    """Dòng của sàn → (giờ mở, số). ``None`` = không đọc được."""
    try:
        opened = from_epoch_ms(row[0])
        values = {name: Decimal(str(row[i])) for name, i in COLUMNS.items()}
    except (TypeError, ValueError, IndexError, KeyError, InvalidOperation):
        return None
    return (opened, values) if all(v.is_finite() for v in values.values()) else None


def compare(s: Series, stored: Iterable[Candle], rows: Iterable[Any], *,
            last: datetime) -> Report:
    """Hàm thuần. ``stored``: bản mới nhất của từng nến. Nến mở sau ``last`` không xét."""
    ours = {c.open_time: c for c in stored if c.open_time <= last}
    if not ours:
        return Report(s, None, last)
    first, step = min(ours), DELTAS[s.timeframe]
    theirs: dict[datetime, Values] = {}
    unreadable = 0
    for row in rows:
        got = _exchange_values(row)
        if got is None or (got[0] - first) % step or theirs.get(got[0], got[1]) != got[1]:
            unreadable += 1
        else:
            theirs[got[0]] = got[1]
    matched, missing, extra, absent, different = 0, [], [], [], []
    t = first
    while t <= last:
        mine, real = ours.get(t), theirs.get(t)
        if mine is None:
            (absent if real is None else missing).append(t)
        elif real is None:
            extra.append(t)
        elif off := tuple((k, Decimal(getattr(mine, k)), v) for k, v in real.items()
                          if getattr(mine, k) != v):
            different.append((t, off))
        else:
            matched += 1
        t += step
    return Report(s, first, last, matched, tuple(missing), tuple(extra), tuple(absent),
                  tuple(different), unreadable)


def arrivals(stored: Iterable[Candle], *, last: datetime, step: timedelta) -> Arrival:
    recent = [c for c in stored if last - WINDOW < c.open_time <= last]
    live = [c for c in recent if not c.flags & {CandleFlag.BACKFILL, CandleFlag.REVISED}]
    delays = sorted(((c.open_time, c.available_at - c.close_time) for c in live),
                    key=lambda x: x[1], reverse=True)
    return Arrival(len(recent), WINDOW // step, tuple(delays),
                   sum(CandleFlag.BACKFILL in c.flags for c in recent),
                   sum(CandleFlag.REVISED in c.flags for c in recent))


def verify_series(src: KlineSource, store: CandleStore, s: Series) -> tuple[Report, Arrival]:
    """Lỗi mạng / giờ server nổi lên cho bên gọi: chưa kiểm xong thì không có báo cáo."""
    ms = src.sync_time()
    if ms is None:
        raise SyncError("SERVER_TIME_UNKNOWN")
    step = DELTAS[s.timeframe]
    last = EPOCH + ((from_epoch_ms(ms) - SETTLED - EPOCH) // step - 1) * step
    stored = store.read(s, as_of=_ALWAYS, limit=1_000_000)
    rows = fetch_range(src, s, stored[0].open_time, last) if stored else []
    return compare(s, stored, rows, last=last), arrivals(stored, last=last, step=step)


# --- in ra ---------------------------------------------------------------------------------------


def _at(t: datetime) -> str:
    return t.astimezone(VN).strftime("%H:%M %d/%m/%Y")


def _span(d: timedelta) -> str:
    sec = int(d.total_seconds())
    if sec < 60:
        return f"{sec} giây"
    if sec < 3600:
        return f"{sec // 60} phút"
    return f"{sec // 3600} giờ {sec % 3600 // 60} phút"


def _count(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _some(items: Sequence[str]) -> str:
    more = len(items) - SHOWN
    return "; ".join(items[:SHOWN]) + (f"; và {_count(more)} nến nữa" if more > 0 else "")


def report_lines(r: Report) -> list[str]:
    name = f"{r.series.symbol} {r.series.timeframe.name}"
    if r.first is None:
        return [f"[THIẾU] {name}: kho chưa có nến nào"]
    head = (f"{name}: khớp {_count(r.matched)} / {_count(r.expected)} nến, mở từ {_at(r.first)} "
            f"tới {_at(r.last)}")
    if r.ok:
        return [f"[KHỚP ] {head}"]
    out = [f"[LỆCH ] {head}"]
    for label, times in (("Sàn có, kho thiếu", r.missing), ("Kho có, sàn không trả", r.extra),
                         ("Cả sàn và kho đều không có", r.absent)):
        if times:
            out.append(f"        {label} {_count(len(times))}: {_some([_at(t) for t in times])}")
    if r.different:
        out.append(f"        Khác số {_count(len(r.different))}: " + _some([
            f"{_at(t)} (" + ", ".join(f"{k}: kho {a}, sàn {b}" for k, a, b in off) + ")"
            for t, off in r.different]))
    if r.unreadable:
        out.append(f"        Sàn trả {_count(r.unreadable)} dòng không đọc được")
    return out


def arrival_lines(name: str, a: Arrival) -> list[str]:
    head = f"{name}: có {a.have} / {a.expected} nến"
    if a.delays:
        t, d = a.delays[0]
        head += f", chậm nhất {_span(d)} sau khi đóng (nến mở {_at(t)})"
    out = [head]
    late = [f"{_at(t)} trễ {_span(d)}" for t, d in a.delays if d > GRACE]
    if late:
        out.append(f"        Trễ quá {_span(GRACE)}, {len(late)} nến: {_some(late)}")
    if a.backfilled:
        out.append(f"        {a.backfilled} nến nạp sẵn lúc cài, không biết trễ hay không")
    if a.revised:
        out.append(f"        {a.revised} nến sàn sửa số sau khi app đã nhận")
    return out


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    from binance_gateway.client import BinanceReadClient
    from binance_gateway.clock import ServerClock
    from binance_gateway.errors import GatewayError, IpBannedError
    from sqlalchemy.exc import SQLAlchemyError

    from crypto_trading.api.app import SAFETY_POLICY
    from crypto_trading.common.time import utcnow
    from crypto_trading.config.binance import endpoints_for
    from crypto_trading.ops.key_monitor import binance_guard
    from crypto_trading.safety.supervisor import SafetySupervisor
    from crypto_trading.storage.repository import SqlRepository

    ap = argparse.ArgumentParser(prog="ct-market verify")
    ap.add_argument("--env", required=True, choices=[e.value for e in BinanceEnv])
    args = ap.parse_args(argv)
    url = (os.environ if env is None else env).get("CT_DATABASE_URL")
    if not url:
        print("Thiếu CT_DATABASE_URL", file=sys.stderr)
        return 2
    benv = BinanceEnv(args.env)
    repo = SqlRepository.from_url(url)
    store = CandleStore(repo)
    client = BinanceReadClient(endpoints_for(benv).futures_rest, server_clock=ServerClock(utcnow),
                               guard=binance_guard(SafetySupervisor(repo, SAFETY_POLICY)))
    print(f"So nến trong kho với Binance {benv.value}. Chỉ đọc, giờ Việt Nam.", flush=True)
    wrong = unfinished = False
    recent: list[str] = []
    try:
        for symbol in SYMBOLS:
            for tf in Timeframe:
                name = f"{symbol} {tf.name}"
                try:
                    report, arrival = verify_series(client, store, Series(benv, symbol, tf))
                except IpBannedError:
                    print("[LỖI  ] Binance đang cấm địa chỉ mạng này (418). Bot đã tự khóa. "
                          "ĐỪNG chạy lại lệnh này.")
                    return 1
                except (GatewayError, SyncError, SQLAlchemyError) as e:
                    # Lỗi DB chỉ nêu loại: nội dung có thể chứa câu lệnh, địa chỉ.
                    why = type(e).__name__ if isinstance(e, SQLAlchemyError) else str(e)
                    print(f"[LỖI  ] {name}: {why}", flush=True)
                    unfinished = True
                    continue
                print("\n".join(report_lines(report)), flush=True)
                wrong = wrong or not report.ok
                if tf is Timeframe.H1:
                    recent += arrival_lines(name, arrival)
                    wrong = wrong or arrival.have != arrival.expected
    finally:
        client.close()
        repo.engine.dispose()
    if recent:
        print(f"{WINDOW.days} ngày gần nhất:")
        print("\n".join(recent))
    if wrong:
        print("KẾT QUẢ: KHÔNG ĐẠT")
    elif unfinished:
        print("KẾT QUẢ: CHƯA KIỂM XONG, chạy lại sau vài phút")
    else:
        print("KẾT QUẢ: ĐẠT, mọi nến khớp 100 %")
    return 1 if wrong or unfinished else 0


if __name__ == "__main__":
    raise SystemExit(main())
