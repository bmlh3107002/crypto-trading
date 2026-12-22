"""Lịch công bố CPI và việc làm (NFP) của BLS (ING-10): **bảng chép tay**, không gọi mạng.

Nguồn: gold_trading@72b7dd2 ``ingestion/sources/bls.py`` (bảng ``bls-schedule-2026.11.13``, người
dùng chép từ trình duyệt ngày 2026-11-13) + ``docs/thiet-ke/24-bls.md``. Trang lịch BLS trả 403 cho
chương trình (thử lại 2026-12-22, cả file ``.ics``); không giả trình duyệt để lách.

- Còn dưới ``EXPIRY`` là hết bảng → ``SourceInvalid`` → CPI, NFP thành "chưa biết", buộc chép mới.
- **Giới hạn:** BLS dời lịch giữa chừng (vd. chính phủ đóng cửa) thì bảng này không tự biết.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from crypto_trading.common.enums import EconomicEvent
from crypto_trading.ingestion.sources.base import ET, CalendarEntry, SourceInvalid, keep_from

TABLE_VERSION = "bls-schedule-2026.11.13"
RELEASE_TIME = time(8, 30)  # mọi dòng: 08:30 AM giờ New York
EXPIRY = timedelta(days=45)

# (tháng số liệu, ngày công bố).
TABLE: dict[EconomicEvent, tuple[tuple[str, str], ...]] = {
    EconomicEvent.CPI: (
        ("2026-10", "2026-11-10"), ("2026-11", "2026-12-10"), ("2026-12", "2027-01-13"),
        ("2027-01", "2027-02-11"), ("2027-02", "2027-03-10"), ("2027-03", "2027-04-13"),
        ("2027-04", "2027-05-12"), ("2027-05", "2027-06-10"), ("2027-06", "2027-07-14"),
        ("2027-07", "2027-08-11"), ("2027-08", "2027-09-14"), ("2027-09", "2027-10-14"),
        ("2027-10", "2027-11-10"), ("2027-11", "2027-12-10")),
    EconomicEvent.NFP: (
        ("2026-10", "2026-11-06"), ("2026-11", "2026-12-04"), ("2026-12", "2027-01-08"),
        ("2027-01", "2027-02-05"), ("2027-02", "2027-03-05"), ("2027-03", "2027-04-02"),
        ("2027-04", "2027-05-07"), ("2027-05", "2027-06-04"), ("2027-06", "2027-07-02"),
        ("2027-07", "2027-08-06"), ("2027-08", "2027-09-03"), ("2027-09", "2027-10-08"),
        ("2027-10", "2027-11-05"), ("2027-11", "2027-12-03")),
}


def check_table(table: dict[EconomicEvent, tuple[tuple[str, str], ...]]) -> None:
    """Tháng số liệu liên tiếp, ngày công bố trong tháng kế tiếp, thứ Hai–Sáu."""
    for rows in table.values():
        prev: tuple[int, int] | None = None
        for period, day in rows:
            y, m = map(int, period.split("-"))
            d, nxt = date.fromisoformat(day), (y + m // 12, m % 12 + 1)
            if prev not in (None, (y, m)) or (d.year, d.month) != nxt or d.weekday() > 4:
                raise SourceInvalid("BLS_BAD_TABLE")
            prev = nxt


def collect(now: datetime) -> list[CalendarEntry]:
    check_table(TABLE)
    out = []
    for event, rows in TABLE.items():
        for period, day in rows:
            at = datetime.combine(date.fromisoformat(day), RELEASE_TIME, tzinfo=ET).astimezone(UTC)
            if at >= keep_from(now):
                out.append(CalendarEntry(f"{event}:{period}", event, at, False,
                                         {"period": period, "flags": [], "table": TABLE_VERSION}))
        if at - now < EXPIRY:
            raise SourceInvalid("BLS_TABLE_EXPIRING")
    return out
