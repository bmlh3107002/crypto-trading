"""Cổng mở lệnh mới (FAST-01..06). Chính sách: ``docs/thiet-ke/01-chan-lenh-theo-tin.md``.

Lệnh mới chỉ được phép khi Safety ``ACTIVE`` **và** không có lý do chặn nào đang hiệu lực. Lý do
chặn được **tính lại mỗi lần đọc** từ lịch, trạng thái nguồn, bộ lọc sàn, giá sống, chênh lệch,
nến và funding: tự hết khi hết nguyên nhân, không đổi công tắc Safety. Không đọc được → chặn. Không
ảnh hưởng thao tác bảo vệ (hủy lệnh chờ, đóng vị thế).

Giá chạy mạnh **không** còn là lý do chặn (DEC-24 bỏ ngày 2026-12-23, DEC-53).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum, unique
from typing import Protocol
from zoneinfo import ZoneInfo

from crypto_trading.common.enums import EconomicEvent, OfficialSource, SourceStatus
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.ingestion.candle_feed import CandleFeed
from crypto_trading.ingestion.live import LivePrices
from crypto_trading.ingestion.official_feed import OfficialFeed, maintenance_state, unknown_events
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.ingestion.sources.fed_news import is_policy
from crypto_trading.storage.official import CalendarRow, CalendarStore, NewsRow, NewsStore

log = logging.getLogger("crypto_trading.entry_gate")
ET = ZoneInfo("America/New_York")
_MIN = timedelta(minutes=1)
#: DEC-16: (chặn trước, chặn sau) giờ công bố.
HIGH, MEDIUM = (15 * _MIN, 15 * _MIN), (5 * _MIN, 10 * _MIN)
#: DEC-93: họp báo Fed kéo dài gần một tiếng nên chặn lâu hơn, tính từ lúc họp báo bắt đầu.
PRESS_AFTER = 60 * _MIN
#: DEC-25: funding dự kiến của kỳ đang chạy từ mức này trở lên, bất kể dấu → chặn cặp đó.
FUNDING_LIMIT = Decimal("0.0003")
#: DEC-26: chặn chừng này kể từ giờ Fed đăng thông cáo chính sách ngoài lịch.
POLICY_HOLD = timedelta(minutes=60)
#: Giờ đăng lệch giờ trên lịch không quá chừng này → đúng lịch, đã có DEC-16 lo.
POLICY_MATCH = timedelta(minutes=5)
#: Xét lâu hơn chừng này (DB treo) → câu trả lời đã cũ, coi như không xét được.
MAX_EVAL = timedelta(seconds=5)
#: Ngày đổi giờ mùa đông dài 25 giờ.
_LOOKBACK = timedelta(hours=26)


@unique
class BlockReason(StrEnum):
    CALENDAR_HIGH = "CALENDAR_HIGH"
    CALENDAR_MEDIUM = "CALENDAR_MEDIUM"
    CALENDAR_WHOLE_DAY = "CALENDAR_WHOLE_DAY"
    CALENDAR_UNKNOWN = "CALENDAR_UNKNOWN"
    #: DEC-26: Fed vừa ra thông cáo chính sách tiền tệ không có trên lịch.
    FED_UNSCHEDULED = "FED_UNSCHEDULED"
    #: Quá 1 giờ không đọc được tin Fed → không biết có thông cáo ngoài lịch hay không.
    FED_NEWS_UNKNOWN = "FED_NEWS_UNKNOWN"
    MAINTENANCE = "MAINTENANCE"
    MAINTENANCE_UNKNOWN = "MAINTENANCE_UNKNOWN"
    DELIST = "DELIST"
    #: Bộ lọc sàn không ``HEALTHY``: cặp ngừng giao dịch, hoặc không biết có lịch gỡ hay không.
    PAIR_UNUSABLE = "PAIR_UNUSABLE"
    #: Giá mua/bán hoặc mark price không có tin mới trong 10 giây (WebSocket đứt, đứng, tin trễ).
    PRICE_STALE = "PRICE_STALE"
    #: DEC-27: chênh lệch mua/bán giãn mạnh, tới khi 60 giây liền không còn vượt ngưỡng.
    SPREAD_WIDE = "SPREAD_WIDE"
    #: Có khung nến chưa có dữ liệu, trễ quá 2 phút sau giờ đóng, hoặc thiếu nến.
    CANDLES_BAD = "CANDLES_BAD"
    FUNDING_HIGH = "FUNDING_HIGH"
    #: Không xét được các lý do trên (DB lỗi…).
    GATE_ERROR = "GATE_ERROR"


@dataclass(frozen=True)
class EntryBlock:
    """``symbol`` = ``None``: chặn mọi cặp. ``until`` = ``None``: tới khi hết nguyên nhân."""
    reason: BlockReason
    symbol: str | None = None
    event: EconomicEvent | None = None
    until: datetime | None = None


@dataclass(frozen=True)
class ComingBlock:
    """Lần chặn theo lịch chưa bắt đầu."""
    reason: BlockReason
    event: EconomicEvent
    start: datetime
    end: datetime


class SafetySwitch(Protocol):
    def allows_new_orders(self) -> bool: ...


def importance(event: EconomicEvent, estimate: str | None) -> BlockReason:
    """DEC-20. Chỉ các loại nêu đích danh là tin vừa; còn lại, kể cả loại lạ → tin mạnh."""
    if event is EconomicEvent.FOMC_MINUTES or (
            event is EconomicEvent.GDP and estimate in ("SECOND", "THIRD")):
        return BlockReason.CALENDAR_MEDIUM
    return BlockReason.CALENDAR_HIGH


def block_window(row: CalendarRow) -> tuple[BlockReason, datetime, datetime]:
    """Khoảng chặn ``[đầu, cuối)`` của một sự kiện, giờ UTC. Dùng chung với EVT-01."""
    if row.all_day:  # DEC-21: 0:00–24:00 giờ New York (ngày đổi giờ dài 23 / 25 giờ)
        day = row.event_at.astimezone(ET).date()
        start = datetime.combine(day, time(0), tzinfo=ET)
        end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=ET)
        reason = BlockReason.CALENDAR_WHOLE_DAY
    else:
        reason = importance(row.event, row.detail.get("estimate"))
        before, after = HIGH if reason is BlockReason.CALENDAR_HIGH else MEDIUM
        if row.event is EconomicEvent.FOMC_PRESS_CONFERENCE:
            after = PRESS_AFTER
        start, end = row.event_at - before, row.event_at + after
    # Ra UTC ngay: phép so hai giờ cùng múi New York bỏ qua đổi giờ.
    return reason, start.astimezone(UTC), end.astimezone(UTC)


def calendar_block(row: CalendarRow, now: datetime) -> EntryBlock | None:
    if row.removed:
        return None
    reason, start, end = block_window(row)
    return EntryBlock(reason, event=row.event, until=end) if start <= now < end else None


def policy_hold(n: NewsRow, calendar: Sequence[CalendarRow]) -> datetime | None:
    """Giữ chặn tới lúc nào vì bài này (DEC-26). ``None`` = không chặn: phát biểu, hoặc thông cáo
    đúng giờ trên lịch Fed. Bài không ghi giờ đăng: tính từ lúc nhận, và không có cách nào khớp với
    lịch. Dùng chung với NWS-01."""
    if not is_policy(n.url):
        return None
    if n.published_at is not None and any(
            r.source is OfficialSource.FED_CALENDAR and not r.removed and not r.all_day
            and abs(n.published_at - r.event_at) <= POLICY_MATCH for r in calendar):
        return None
    return (n.published_at or n.available_at) + POLICY_HOLD


def policy_block(news: list[NewsRow], calendar: list[CalendarRow],
                 now: datetime) -> EntryBlock | None:
    """Thông cáo chính sách ngoài lịch còn trong khoảng giữ chặn; nhiều bài → tới bài muộn nhất."""
    end = max((h for n in news if (h := policy_hold(n, calendar)) is not None), default=now)
    return EntryBlock(BlockReason.FED_UNSCHEDULED, until=end) if now < end else None


class EntryGate:
    def __init__(self, safety: SafetySwitch, calendar: CalendarStore, news: NewsStore,
                 official: OfficialFeed | None, rules: RulesFeed | None,
                 live: LivePrices | None, candles: CandleFeed | None,
                 symbols: tuple[str, ...], *, clock: Clock = utcnow) -> None:
        self._safety, self._calendar, self._news = safety, calendar, news
        self._official, self._rules, self._symbols = official, rules, symbols
        self._live, self._candles, self._clock = live, candles, clock

    def blocks(self) -> list[EntryBlock]:
        """Mọi lý do đang chặn (ngoài công tắc Safety). Không ném lỗi: không xét được → chặn, và
        Dashboard vẫn xem được trạng thái Safety."""
        try:
            started = self._clock()
            out = self._blocks(started)
            if not timedelta(0) <= self._clock() - started <= MAX_EVAL:
                raise TimeoutError
            return out
        except Exception as e:  # noqa: BLE001 — mặc định an toàn
            log.error("không xét được cổng mở lệnh", extra={"error_type": type(e).__name__})
            return [EntryBlock(BlockReason.GATE_ERROR)]

    def coming(self, within: timedelta) -> list[ComingBlock] | None:
        """Các lần chặn theo lịch bắt đầu trong ``within`` tới, sớm trước. ``None`` = không đọc được
        lịch. Rỗng chỉ có nghĩa là không có khi ``blocks`` không báo ``CALENDAR_UNKNOWN``."""
        try:
            now = self._clock()
            rows = self._calendar.read(as_of=now, start=now, end=now + within + HIGH[0] + _MIN)
            windows = [(*block_window(r), r.event) for r in rows if not r.removed]
            return sorted((ComingBlock(reason, event, start, end)
                           for reason, start, end, event in windows if now < start <= now + within),
                          key=lambda c: c.start)
        except Exception as e:  # noqa: BLE001 — mặc định an toàn, như ``blocks``
            log.error("không đọc được lịch sắp tới", extra={"error_type": type(e).__name__})
            return None

    def _blocks(self, now: datetime) -> list[EntryBlock]:
        R = BlockReason
        sources = self._official.views() if self._official is not None else []
        out = [EntryBlock(R.CALENDAR_UNKNOWN, event=e) for e in unknown_events(sources)]  # DEC-22
        rows = self._calendar.read(as_of=now, start=now - _LOOKBACK, end=now + HIGH[0] + _MIN)
        out += [b for r in rows if (b := calendar_block(r, now)) is not None]
        fed = OfficialSource.FED_NEWS
        if not any(v.source is fed and v.status is SourceStatus.HEALTHY for v in sources):
            out.append(EntryBlock(R.FED_NEWS_UNKNOWN))
        # Tin đã biết vẫn chặn đủ thời gian kể cả khi nguồn vừa chết.
        policy = policy_block(self._news.latest(fed, as_of=now, limit=50), rows, now)
        if policy is not None:
            out.append(policy)
        maintenance, _ = maintenance_state(self._official, self._news, now)
        if maintenance is not False:  # DEC-23: không biết cũng chặn
            out.append(EntryBlock(R.MAINTENANCE if maintenance else R.MAINTENANCE_UNKNOWN))
        series = self._candles.views if self._candles is not None else []
        ok = SourceStatus.HEALTHY
        for s in self._symbols:
            views = self._rules.views(s) if self._rules is not None else []
            if any(v.rules is not None and v.rules.delist_at is not None for v in views):  # DEC-17
                out.append(EntryBlock(R.DELIST, s))
            if not views or any(v.status is not ok for v in views):
                out.append(EntryBlock(R.PAIR_UNUSABLE, s))
            mark, mark_status = self._live.mark(s) if self._live is not None else (None, None)
            if self._live is None or self._live.quote(s)[1] is not ok or mark_status is not ok:
                out.append(EntryBlock(R.PRICE_STALE, s))
            wide = self._live.wide_spread(s) if self._live is not None else None
            if wide is not None:
                out.append(EntryBlock(R.SPREAD_WIDE, s, until=wide.until))
            # Số cũ thì đã chặn bằng PRICE_STALE; vẫn nêu funding nếu số cuối cùng thấy là cao.
            if mark is not None and abs(mark.funding_rate) >= FUNDING_LIMIT:
                out.append(EntryBlock(R.FUNDING_HIGH, s))
            mine = [c.status for c in series if c.symbol == s]
            if not mine or any(c is not ok for c in mine):
                out.append(EntryBlock(R.CANDLES_BAD, s))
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
