"""Kiểm Gate GĐ4 (MKV-03): trong N giờ qua, lúc nào có và lúc nào không có nhận định. Chỉ đọc, chạy
được khi backend đang chạy:

    docker exec ct-backend ct-views

Nhận định chỉ đổi khi có kết quả mới, khi một kết quả hết hạn, hoặc khi nó quá cũ để xét. Lệnh này
tính lại **đúng tại từng mốc đó**, không lấy mẫu, nên không khoảng trống nào bị sót.

Mã thoát: 0 = ĐẠT, 1 = có khoảng trống từ ``GAP`` trở lên, 2 = không kiểm được (chưa đủ giờ, lỗi).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from crypto_trading.common.time import ensure_utc, utcnow
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.contracts.market_view import MarketView
from crypto_trading.fusion.market_view import REQUIRED, VERSIONS, build
from crypto_trading.ingestion.candle_feed import SYMBOLS
from crypto_trading.orchestrator.jobs import JobRow
from crypto_trading.storage.job_log import RESULTS_LOOKBACK, JobLogStore
from crypto_trading.storage.repository import SqlRepository

DB_VAR = "CT_DATABASE_URL"
HOURS = 72  # Gate: chạy ≥ 3 ngày
#: Đầu mỗi giờ job xong trong khoảng nửa phút, và kết quả cũ còn hạn thêm 2 phút: chạy bình thường
#: thì không có khoảng trống nào.
GAP = timedelta(minutes=5)


@dataclass(frozen=True)
class Span:
    """``start <= t < end``: nhận định không đổi. ``view`` là nhận định tại ``start``."""
    start: datetime
    end: datetime
    view: MarketView

    @property
    def length(self) -> timedelta:
        return self.end - self.start


def spans(rows: Sequence[JobRow], symbol: str, start: datetime, end: datetime) -> list[Span]:
    """``rows``: mọi kết quả của phiên bản đang chạy có thể còn dùng trong khoảng này, theo thứ tự
    ghi."""
    mine = [r for r in rows if r.result["symbol"] in (symbol, None)]
    points = {start}
    for r in mine:
        expires = AnalystOutput.model_validate(r.result).expires_at
        points |= {p for p in (r.at, expires, r.at + RESULTS_LOOKBACK) if start < p < end}
    out: list[Span] = []
    marks = sorted(points)
    for a, b in zip(marks, [*marks[1:], end], strict=True):
        known = {r.job_type: r for r in mine if a - RESULTS_LOOKBACK < r.at <= a}
        v = build(known, symbol=symbol, now=a)
        if out and out[-1].view.view_id == v.view_id:
            out[-1] = replace(out[-1], end=b)
        else:
            out.append(Span(a, b, v))
    return out


def gaps(found: Sequence[Span]) -> list[tuple[datetime, datetime, tuple[str, ...]]]:
    """Các khoảng liền nhau không có nhận định, kèm mọi lý do đã gặp trong khoảng đó."""
    out: list[tuple[datetime, datetime, tuple[str, ...]]] = []
    for s in found:
        if s.view.usable:
            continue
        if out and out[-1][1] == s.start:
            a, _, why = out[-1]
            out[-1] = (a, s.end, tuple(dict.fromkeys(why + s.view.reasons)))
        else:
            out.append((s.start, s.end, s.view.reasons))
    return out


def first_possible(rows: Sequence[JobRow]) -> datetime | None:
    """Lúc sớm nhất mọi bản bắt buộc đã chạy ít nhất một lần; ``None`` = có bản chưa chạy."""
    first = {n: min((r.at for r in rows if r.job_type == n), default=None) for n in REQUIRED}
    return None if None in first.values() else max(first.values())


def report(rows: Sequence[JobRow], *, hours: float, now: datetime) -> tuple[int, list[str]]:
    begin = first_possible(rows)
    if begin is None:
        return 2, ["KHÔNG ĐỦ DỮ LIỆU: có bản phân tích bắt buộc chưa chạy lần nào"]
    wanted = now - timedelta(hours=hours)
    start = max(begin, wanted)
    if start >= now:
        return 2, ["KHÔNG ĐỦ DỮ LIỆU: vừa mới bắt đầu"]
    total = now - start
    lines = [f"Xét {total / timedelta(hours=1):.1f} giờ, từ {start.isoformat(timespec='seconds')} "
             f"tới {now.isoformat(timespec='seconds')}"]
    bad = 0
    for symbol in SYMBOLS:
        found = spans(rows, symbol, start, now)
        usable = [s for s in found if s.view.usable]
        full = sum((s.length for s in usable if not s.view.quality_flags), timedelta(0))
        lines.append(
            f"{symbol}: có nhận định {sum((s.length for s in usable), timedelta(0)) / total:.2%} "
            f"thời gian, trong đó đủ cả năm bản và không có điểm yếu {full / total:.2%}")
        for a, b, why in gaps(found):
            if b - a >= GAP:
                bad += 1
                lines.append(f"  - không có nhận định {(b - a) / timedelta(minutes=1):.0f} phút, "
                             f"{a.isoformat(timespec='seconds')} → "
                             f"{b.isoformat(timespec='seconds')}: {', '.join(why)}")
    if bad:
        return 1, [*lines, f"KHÔNG ĐẠT: {bad} khoảng trống từ {GAP // timedelta(minutes=1)} phút "
                           "trở lên, cần giải thích từng khoảng"]
    if start > wanted:
        return 2, [*lines, f"CHƯA ĐỦ GIỜ: cần {hours:g} giờ. Tới giờ chưa có khoảng trống nào"]
    return 0, [*lines, "ĐẠT"]


def _hours(text: str) -> float:
    value = float(text)
    if not 0 < value <= 24 * 31:
        raise argparse.ArgumentTypeError("số giờ phải lớn hơn 0 và không quá 744")
    return value


def main(argv: list[str] | None = None, repo: SqlRepository | None = None,
         now: datetime | None = None) -> int:
    p = argparse.ArgumentParser(prog="ct-views", description=(
        "Lúc nào có và lúc nào không có nhận định thị trường, tính lại từ nhật ký (chỉ đọc)"))
    p.add_argument("--hours", type=_hours, default=HOURS,
                   help=f"số giờ gần nhất (mặc định {HOURS})")
    hours = p.parse_args(argv).hours
    if repo is None:
        url = os.environ.get(DB_VAR)
        if not url:
            print(f"Thiếu {DB_VAR}: chạy lệnh này bên trong container backend.", file=sys.stderr)
            return 2
        repo = SqlRepository.from_url(url, read_only=True)
    now = ensure_utc(now or utcnow())
    try:
        rows = JobLogStore(repo).results_between(
            VERSIONS, since=now - timedelta(hours=hours) - RESULTS_LOOKBACK, until=now)
        code, lines = report(rows, hours=hours, now=now)
    except Exception as e:  # noqa: BLE001 — không in URL / thông điệp có thể chứa bí mật
        print(f"LỖI {type(e).__name__}: không kiểm được", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
