"""Sự kiện kinh tế Mỹ (EVT-01): tin nào sắp ra, tin nào vừa ra, mạnh hay vừa, lúc nào không mở lệnh
mới. Thiết kế, số đo: ``docs/thiet-ke/07-su-kien.md``.

Chỉ mô tả lịch; **không** đoán số liệu hay chiều giá, và **không** phải cổng chặn. Mức quan trọng
và khoảng chặn lấy từ chính hàm của cổng chặn (DEC-16, DEC-20, DEC-21, DEC-93) nên hai bên không
lệch nhau. Đổi luật ở đây hoặc ở hàm đó → tăng ``VERSION``.

Kết quả chỉ ghi **giờ tuyệt đối**, không ghi "còn bao lâu" hay "đang trong khoảng chặn": nơi đọc tự
so với giờ lúc đọc, nên kết quả không sai dần trong một giờ chờ lần chạy sau.

Ý tưởng: gold_trading@72b7dd2 ``analysts/event.py``. Khác: chưa có số dự báo nên không nói bất ngờ
hay không; nguồn chết thì không có đặc trưng nào, thay vì danh sách thiếu.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from crypto_trading.common.enums import OfficialSource, SourceStatus, Timeframe
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.ingestion.candle_feed import GRACE, MARKET_ENV, SYMBOLS
from crypto_trading.ingestion.official_feed import CALENDAR_STALE, EVENTS_OF, source_status
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.safety.entry_gate import BlockReason, block_window, importance
from crypto_trading.storage.official import CalendarRow, CalendarStore, CheckStore, LastChecks

ANALYST, VERSION = "EVENT", "event-2"
#: Nhịp chạy: bộ điều phối không có đồng hồ hẹn giờ, nên đi theo nến H1 (DEC-03) của **một** cặp.
#: Nến cặp đó không về → kết quả tự hết hạn.
TRIGGER = f"{MARKET_ENV.value}:{SYMBOLS[0]}:{Timeframe.H1.value}"
AHEAD, RECENT = timedelta(days=7), timedelta(hours=24)
#: Đọc rộng hơn ``AHEAD``: cần biết lịch của mỗi nguồn kéo tới đâu.
_FAR, _DAY = timedelta(days=800), timedelta(hours=26)
_WORST = (SourceStatus.INVALID, SourceStatus.MISSING, SourceStatus.STALE)


def _item(r: CalendarRow) -> dict[str, Any]:
    _, start, end = block_window(r)
    strong = importance(r.event, r.detail.get("estimate")) is BlockReason.CALENDAR_HIGH
    return {
        "source": r.source.value, "key": r.key, "event": r.event.value,
        "period": r.detail.get("period"), "estimate": r.detail.get("estimate"),
        "importance": "HIGH" if strong else "MEDIUM",
        #: ``time_known`` sai: ``event_at`` chỉ là 0:00 giờ New York của ngày đó.
        "event_at": r.event_at.isoformat(), "time_known": not r.all_day,
        "block_from": start.isoformat(), "block_until": end.isoformat()}


def analyze(rows: Sequence[CalendarRow], checks: Mapping[OfficialSource, LastChecks], *,
            now: datetime) -> AnalystOutput:
    """``rows``: bản mới nhất đã biết tại ``now``. ``checks``: các lần tải đã biết tại ``now``."""
    never = LastChecks(None, False)
    rows = [r for r in rows if not r.removed]
    problems: list[tuple[str, SourceStatus]] = []
    used, ends = {}, []
    for s in EVENTS_OF:
        c = checks.get(s, never)
        status = source_status(c.last_ok_at, c.invalid, CALENDAR_STALE, now)
        used[s.value] = c.last_ok_at and c.last_ok_at.isoformat()
        last = max((r.event_at for r in rows if r.source is s), default=None)
        if status is not SourceStatus.HEALTHY:
            problems.append((f"{s.value}_UNKNOWN", status))
        elif last is None or last < now + AHEAD:
            # Lịch không kéo tới hết khoảng đang xét: "không có tin" lúc đó chỉ là chưa biết.
            problems.append((f"{s.value}_SHORT", SourceStatus.MISSING))
        else:
            ends.append(last)
    base: dict[str, Any] = {
        "analyst": ANALYST, "version": VERSION, "as_of": now, "computed_at": now,
        "expires_at": now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1) + GRACE}
    if problems:
        found = {status for _, status in problems}
        return AnalystOutput(**base, status=next(w for w in _WORST if w in found), data_quality=0,
                             drivers=tuple(code for code, _ in problems), input={"checks": used})

    picked = []
    for r in sorted(rows, key=lambda r: (r.event_at, r.source.value, r.key)):
        # Chưa rõ giờ → coi như ra tin ở cuối ngày: chưa hết ngày thì vẫn là tin sắp ra.
        done = block_window(r)[2] if r.all_day else r.event_at
        if now - RECENT <= done and r.event_at <= now + AHEAD:
            picked.append(r)
    events = [_item(r) for r in picked]
    windows = [block_window(r)[1:] for r in picked]
    unclear = any(r.all_day and end > now for r, (_, end) in zip(picked, windows, strict=True))
    ahead = any(end > now for _, end in windows)
    return AnalystOutput(
        **base, status=SourceStatus.HEALTHY, data_quality=0.5 if unclear else 1.0,
        drivers=("EVENTS_AHEAD" if ahead else "NO_EVENTS_AHEAD",),
        # Trong lúc kết quả này còn hạn có lúc nào không được mở lệnh mới vì tin.
        risk_flags=("EVENT_WINDOW",) if any(start < base["expires_at"] and end > now
                                            for start, end in windows) else (),
        quality_flags=("EVENT_TIME_UNKNOWN",) if unclear else (),
        features={"events": events, "calendar_until": min(ends).isoformat()},
        input={"checks": used, "rows": [[r.source.value, r.key, r.revision] for r in picked]})


def event_handler(calendar: CalendarStore, checks: CheckStore) -> Handler:
    def run(event: Event, now: datetime) -> dict[str, Any]:
        rows = calendar.read(as_of=now, start=now - RECENT - _DAY, end=now + _FAR)
        return analyze(rows, checks.last(as_of=now), now=now).model_dump(mode="json")

    return Handler(ANALYST, VERSION, lambda e: e.event_type is EventType.CANDLE_CLOSED
                   and e.subject == TRIGGER, run, latest_only=True, deadline=timedelta(seconds=15))
