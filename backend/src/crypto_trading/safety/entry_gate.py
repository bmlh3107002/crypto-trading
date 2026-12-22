"""Cổng mở lệnh mới (FAST-01): ``docs/thiet-ke/01-chan-lenh-theo-tin.md`` (DEC-16, 17, 20..23).

Lệnh mới chỉ được phép khi Safety ``ACTIVE`` **và** không có lý do chặn nào đang hiệu lực. Lý do
chặn được **tính lại mỗi lần đọc** từ lịch, trạng thái nguồn và bộ lọc sàn: tự hết khi hết nguyên
nhân, không đổi công tắc Safety. Không đọc được → chặn. Không ảnh hưởng thao tác bảo vệ (hủy lệnh
chờ, đóng vị thế).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import StrEnum, unique
from typing import Protocol
from zoneinfo import ZoneInfo

from crypto_trading.common.enums import EconomicEvent, SourceStatus
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.ingestion.official_feed import OfficialFeed, maintenance_state, unknown_events
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.storage.official import CalendarRow, CalendarStore, NewsStore

log = logging.getLogger("crypto_trading.entry_gate")
ET = ZoneInfo("America/New_York")
_MIN = timedelta(minutes=1)
#: DEC-16: (chặn trước, chặn sau) giờ công bố.
HIGH, MEDIUM = (15 * _MIN, 15 * _MIN), (5 * _MIN, 10 * _MIN)
#: Ngày đổi giờ mùa đông dài 25 giờ.
_LOOKBACK = timedelta(hours=26)


@unique
class BlockReason(StrEnum):
    CALENDAR_HIGH = "CALENDAR_HIGH"
    CALENDAR_MEDIUM = "CALENDAR_MEDIUM"
    CALENDAR_WHOLE_DAY = "CALENDAR_WHOLE_DAY"
    CALENDAR_UNKNOWN = "CALENDAR_UNKNOWN"
    MAINTENANCE = "MAINTENANCE"
    MAINTENANCE_UNKNOWN = "MAINTENANCE_UNKNOWN"
    DELIST = "DELIST"
    #: Bộ lọc sàn không ``HEALTHY``: cặp ngừng giao dịch, hoặc không biết có lịch gỡ hay không.
    PAIR_UNUSABLE = "PAIR_UNUSABLE"
    #: Không xét được các lý do trên (DB lỗi…).
    GATE_ERROR = "GATE_ERROR"


@dataclass(frozen=True)
class EntryBlock:
    """``symbol`` = ``None``: chặn mọi cặp. ``until`` = ``None``: tới khi hết nguyên nhân."""
    reason: BlockReason
    symbol: str | None = None
    event: EconomicEvent | None = None
    until: datetime | None = None


class SafetySwitch(Protocol):
    def allows_new_orders(self) -> bool: ...


def importance(event: EconomicEvent, estimate: str | None) -> BlockReason:
    """DEC-20. Chỉ các loại nêu đích danh là tin vừa; còn lại, kể cả loại lạ → tin mạnh."""
    if event is EconomicEvent.FOMC_MINUTES or (
            event is EconomicEvent.GDP and estimate in ("SECOND", "THIRD")):
        return BlockReason.CALENDAR_MEDIUM
    return BlockReason.CALENDAR_HIGH


def calendar_block(row: CalendarRow, now: datetime) -> EntryBlock | None:
    """Khoảng chặn ``[đầu, cuối)`` của một sự kiện, nếu đang trong khoảng đó."""
    if row.removed:
        return None
    if row.all_day:  # DEC-21: 0:00–24:00 giờ New York (ngày đổi giờ dài 23 / 25 giờ)
        day = row.event_at.astimezone(ET).date()
        start = datetime.combine(day, time(0), tzinfo=ET)
        end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=ET)
        reason = BlockReason.CALENDAR_WHOLE_DAY
    else:
        reason = importance(row.event, row.detail.get("estimate"))
        before, after = HIGH if reason is BlockReason.CALENDAR_HIGH else MEDIUM
        start, end = row.event_at - before, row.event_at + after
    # So theo UTC: phép so hai giờ cùng múi New York bỏ qua đổi giờ.
    start, end = start.astimezone(now.tzinfo), end.astimezone(now.tzinfo)
    return EntryBlock(reason, event=row.event, until=end) if start <= now < end else None


class EntryGate:
    def __init__(self, safety: SafetySwitch, calendar: CalendarStore, news: NewsStore,
                 official: OfficialFeed | None, rules: RulesFeed | None, symbols: tuple[str, ...],
                 *, clock: Clock = utcnow) -> None:
        self._safety, self._calendar, self._news = safety, calendar, news
        self._official, self._rules, self._symbols = official, rules, symbols
        self._clock = clock

    def blocks(self) -> list[EntryBlock]:
        """Mọi lý do đang chặn (ngoài công tắc Safety). Không ném lỗi: không xét được → chặn, và
        Dashboard vẫn xem được trạng thái Safety."""
        try:
            return self._blocks()
        except Exception as e:  # noqa: BLE001 — mặc định an toàn
            log.error("không xét được cổng mở lệnh", extra={"error_type": type(e).__name__})
            return [EntryBlock(BlockReason.GATE_ERROR)]

    def _blocks(self) -> list[EntryBlock]:
        now, R = self._clock(), BlockReason
        out = [EntryBlock(R.CALENDAR_UNKNOWN, event=e)  # DEC-22
               for e in unknown_events(self._official.views() if self._official else [])]
        rows = self._calendar.read(as_of=now, start=now - _LOOKBACK, end=now + HIGH[0] + _MIN)
        out += [b for r in rows if (b := calendar_block(r, now)) is not None]
        maintenance, _ = maintenance_state(self._official, self._news, now)
        if maintenance is not False:  # DEC-23: không biết cũng chặn
            out.append(EntryBlock(R.MAINTENANCE if maintenance else R.MAINTENANCE_UNKNOWN))
        for s in self._symbols:
            views = self._rules.views(s) if self._rules is not None else []
            if any(v.rules is not None and v.rules.delist_at is not None for v in views):  # DEC-17
                out.append(EntryBlock(R.DELIST, s))
            if not views or any(v.status is not SourceStatus.HEALTHY for v in views):
                out.append(EntryBlock(R.PAIR_UNUSABLE, s))
        return out

    def allowed_symbols(self, blocks: list[EntryBlock]) -> list[str]:
        """Cặp được mở lệnh mới, ứng với danh sách vừa đọc và công tắc Safety lúc này."""
        blocked = {b.symbol for b in blocks}
        if None in blocked or not self._safety.allows_new_orders():
            return []
        return [s for s in self._symbols if s not in blocked]

    def allows_new_orders(self, symbol: str) -> bool:
        """Gọi **ngay trước** khi gửi lệnh vào (GĐ9), không giữ kết quả."""
        return symbol in self.allowed_symbols(self.blocks())
