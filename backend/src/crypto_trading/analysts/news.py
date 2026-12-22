"""Tin Fed (NWS-01): 7 ngày qua Fed ra tin gì, loại nào, có đúng lịch không. Thiết kế, số đo:
``docs/thiet-ke/09-tin-tuc.md``.

**Luật cố định, chỉ nhận ra loại tin** (người dùng chọn 2026-12-23); không hiểu nội dung, không nói
"cứng rắn" hay "nới lỏng", không đoán chiều giá, **không** phải cổng chặn. Lúc hết giữ chặn vì thông
cáo ngoài lịch lấy từ chính hàm của cổng chặn (DEC-26). Đổi luật ở đây hoặc ở hàm đó → tăng
``VERSION``.

Kết quả **không chép tiêu đề**: đó là chữ từ bên ngoài, bước sau chỉ được nhận nhãn trong danh sách
cố định. Nơi hiển thị tự lấy tiêu đề theo ``key``.

Ý tưởng: gold_trading@72b7dd2 ``analysts/news.py``, ``ingestion/news_tags.py`` (chế độ chỉ dùng
luật). Khác: nhận loại thông cáo theo trọn mẫu tiêu đề thay vì đếm từ khóa chủ đề.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from enum import StrEnum, unique
from typing import Any

from crypto_trading.common.enums import OfficialSource, SourceStatus
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.ingestion.candle_feed import GRACE
from crypto_trading.ingestion.official_feed import CALENDAR_STALE, NEWS_STALE, source_status
from crypto_trading.ingestion.sources.fed_news import SITE, is_policy
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.safety.entry_gate import POLICY_MATCH, policy_hold
from crypto_trading.storage.official import (
    CalendarRow,
    CalendarStore,
    CheckStore,
    LastChecks,
    NewsRow,
    NewsStore,
)

ANALYST, VERSION = "NEWS", "news-1"
WINDOW = timedelta(days=7)
#: ``READ`` bằng số bài cổng chặn đọc. Nhiều nhất từ 2017 là 12 bài trong 7 ngày (3/2020).
READ, LIMIT = 50, 30


@unique
class NewsKind(StrEnum):
    FOMC_STATEMENT = "FOMC_STATEMENT"
    FOMC_PROJECTIONS = "FOMC_PROJECTIONS"
    FOMC_MINUTES = "FOMC_MINUTES"
    DISCOUNT_MINUTES = "DISCOUNT_MINUTES"
    #: Thông cáo không khớp mẫu nào: từ lịch họp năm sau tới gói cứu trợ khẩn cấp.
    POLICY_OTHER = "POLICY_OTHER"
    SPEECH = "SPEECH"
    TESTIMONY = "TESTIMONY"


_K = NewsKind
#: Khớp **trọn** tiêu đề: khác một chút thì thành ``POLICY_OTHER``, không đoán. Đã thử trên mọi
#: thông cáo chính sách tiền tệ 2016–2026.
_TITLES = tuple((kind, re.compile(pattern, re.I)) for kind, pattern in (
    (_K.FOMC_STATEMENT, r"Federal Reserve issues FOMC statement"),
    (_K.FOMC_PROJECTIONS, r"Federal Reserve Board and Federal Open Market Committee release "
                          r"economic projections from .+"),
    (_K.FOMC_MINUTES, r"Minutes of the Federal Open Market Committee, .+"),
    (_K.DISCOUNT_MINUTES, r"Minutes of the Board's discount rate meetings? .+")))
#: Biên độ giá giờ ra tin so với cùng giờ ngày thường, đo trên 2 năm: ``BIG`` khoảng 3 lần,
#: ``USUAL`` gần như giờ thường, ``UNKNOWN`` chưa đủ lần để kết luận.
_MOVE = {_K.FOMC_STATEMENT: "BIG", _K.FOMC_PROJECTIONS: "BIG", _K.POLICY_OTHER: "UNKNOWN"}


def classify(title: str, url: str | None) -> NewsKind:
    if not is_policy(url):
        assert url is not None
        return _K.TESTIMONY if url.startswith(f"{SITE}newsevents/testimony/") else _K.SPEECH
    title = title.replace("\u2019", "'").strip()  # Fed dùng lẫn hai loại dấu nháy
    return next((k for k, p in _TITLES if p.fullmatch(title)), _K.POLICY_OTHER)


def analyze(news: Sequence[NewsRow], calendar: Sequence[CalendarRow],
            checks: Mapping[OfficialSource, LastChecks], *, now: datetime) -> AnalystOutput:
    """``news``, ``calendar``: bản mới nhất đã biết tại ``now``. ``checks``: các lần tải."""
    def health(source: OfficialSource, stale_after: timedelta) -> tuple[str | None, SourceStatus]:
        c = checks.get(source, LastChecks(None, False))
        return (c.last_ok_at and c.last_ok_at.isoformat(),
                source_status(c.last_ok_at, c.invalid, stale_after, now))
    fed_at, status = health(OfficialSource.FED_NEWS, NEWS_STALE)
    calendar_at, calendar_status = health(OfficialSource.FED_CALENDAR, CALENDAR_STALE)
    if status is SourceStatus.HEALTHY and not news:
        status = SourceStatus.MISSING  # tải được thì phải có bài: feed trống đã bị coi là hỏng
    used: dict[str, Any] = {"checks": {OfficialSource.FED_NEWS.value: fed_at,
                                       OfficialSource.FED_CALENDAR.value: calendar_at}}
    base: dict[str, Any] = {
        "analyst": ANALYST, "version": VERSION, "as_of": now, "computed_at": now,
        "expires_at": now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1) + GRACE}
    if status is not SourceStatus.HEALTHY:
        return AnalystOutput(**base, status=status, data_quality=0,
                             drivers=("FED_NEWS_UNKNOWN",), input=used)

    recent = [n for n in news if (n.published_at or n.available_at) >= now - WINDOW]
    items, kinds, holds, flags = [], set(), [], []
    for n in recent[:LIMIT]:
        kind, hold = classify(n.title, n.url), policy_hold(n, calendar)
        kinds.add(kind)
        holds.append(hold)
        items.append({
            "key": n.key, "revision": n.revision, "kind": kind.value,
            "typical_move": _MOVE.get(kind, "USUAL"),
            #: ``None`` = Fed không ghi giờ, không đoán.
            "published_at": n.published_at and n.published_at.isoformat(),
            "known_at": n.available_at.isoformat(),
            #: Chỉ thông cáo **ngoài lịch** mới có.
            "hold_until": hold and hold.isoformat()})
    if any(n.published_at is None for n in recent):
        flags.append("NEWS_TIME_UNKNOWN")
    if calendar_status is not SourceStatus.HEALTHY:
        flags.append("FED_CALENDAR_UNKNOWN")  # không chắc thông cáo nào là ngoài lịch
    if len(recent) > LIMIT:
        flags.append("NEWS_TRUNCATED")
    talks = {_K.SPEECH, _K.TESTIMONY}
    driver = "NO_FED_NEWS" if not kinds else "TALKS_ONLY" if kinds <= talks else "POLICY_NEWS"
    return AnalystOutput(
        **base, status=SourceStatus.HEALTHY, data_quality=0.5 if flags else 1.0,
        drivers=(driver,), quality_flags=tuple(flags),
        risk_flags=("FED_HOLD",) if any(h is not None and h > now for h in holds) else (),
        features={"items": items}, input=used)


def news_handler(news: NewsStore, calendar: CalendarStore, checks: CheckStore,
                 trigger: str) -> Handler:
    """Chạy ngay khi có bài mới hoặc bài được sửa, khi vừa đọc lại được nguồn, và mỗi giờ theo nến
    ``trigger``."""
    fed = OfficialSource.FED_NEWS

    def wants(e: Event) -> bool:
        return (e.event_type is EventType.NEWS_PUBLISHED and e.subject.startswith(f"{fed.value}:")
                or e.event_type is EventType.SOURCE_RECOVERED and e.subject == fed.value
                or e.event_type is EventType.CANDLE_CLOSED and e.subject == trigger)

    def run(event: Event, now: datetime) -> dict[str, Any]:
        rows = calendar.read(as_of=now, start=now - WINDOW - POLICY_MATCH, end=now + WINDOW)
        return analyze(news.latest(fed, as_of=now, limit=READ), rows, checks.last(as_of=now),
                       now=now).model_dump(mode="json")

    return Handler(ANALYST, VERSION, wants, run, latest_only=True, group=lambda e: ANALYST,
                   deadline=timedelta(seconds=15))
