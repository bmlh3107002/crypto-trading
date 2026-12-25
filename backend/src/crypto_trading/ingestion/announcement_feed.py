"""Nghe kênh thông báo của Binance suốt ngày và cất lại (ING-11, DEC-18).

Chỉ để **xem**: không chặn lệnh, không báo Telegram, tách khỏi ``OfficialFeed`` nên hỏng thì không
phần nào khác bị chậm hay bị chặn theo.

Sàn chỉ gửi mỗi thông báo **một lần**, không có đường hỏi lại: thông báo ra lúc đang mất kết nối là
mất hẳn. Vì vậy trạng thái luôn kèm lúc bắt đầu nghe, và thông báo đã nhận mà DB chưa ghi được thì
giữ trong bộ nhớ để ghi lại.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum, unique
from typing import Protocol

from binance_gateway.announcements import Announcement, AnnouncementError, Heard
from binance_gateway.errors import GatewayError

from crypto_trading.common.enums import OfficialSource
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.ingestion.sources.fed_news import MAX_SUMMARY, MAX_TITLE, NewsItem, clean
from crypto_trading.storage.official import NewsStore

log = logging.getLogger("crypto_trading.announcements")

#: Sàn ngắt mọi kết nối sau 24 giờ: tự thôi trước rồi nối lại ngay.
SESSION = timedelta(hours=23)
BASE_RETRY, MAX_RETRY = timedelta(minutes=1), timedelta(hours=1)
#: Nghe được chừng này rồi mới đứt thì không tính là hỏng liên tiếp. Ngắn hơn thì lùi dần, vì nối
#: đi nối lại có thể bị sàn cấm IP.
STEADY = timedelta(minutes=10)
#: ``listen`` gọi lại khoảng mỗi giây; im lâu hơn thế này là máy ngủ hoặc luồng đã chết.
ALIVE = timedelta(seconds=60)
SAVE_RETRY = timedelta(seconds=10)
#: Đủ cho nhiều ngày thông báo khi DB hỏng.
MAX_WAITING = 200
MAX_CATEGORY, _MAX_BODY = 100, 100_000
_AHEAD = timedelta(minutes=5)
_TICK = 5.0


@unique
class AnnouncementStatus(StrEnum):
    OFF = "OFF"  # chưa cài khóa tài khoản thật
    WAITING_KEY = "WAITING_KEY"  # chưa kiểm xong quyền khóa, hoặc khóa có quyền thừa
    CONNECTING = "CONNECTING"
    LISTENING = "LISTENING"
    DOWN = "DOWN"


@dataclass(frozen=True)
class AnnouncementView:
    status: AnnouncementStatus
    #: Chỉ có khi đang nghe. Thông báo ra trước lúc này có thể thiếu.
    since: datetime | None = None
    #: Lần nối gần nhất hỏng vì gì.
    error: str | None = None
    #: Đã nhận nhưng chưa ghi được vào DB.
    unsaved: int = 0


class Listen(Protocol):
    def __call__(self, *, seconds: float, on_news: Callable[[Announcement], None],
                 beat: Callable[[Heard], bool]) -> Heard: ...


def to_item(a: Announcement, now: datetime) -> NewsItem | None:
    """``None``: làm sạch xong không còn tiêu đề. Giờ đăng vô lý → để trống, không đoán."""
    title = clean(a.title, MAX_TITLE)
    if not title:
        return None
    try:
        at = datetime.fromtimestamp(a.published_ms / 1000, UTC)
    except (OverflowError, ValueError, OSError):
        at = None
    if at is not None and at > now + _AHEAD:
        at = None
    # Sàn không gửi mã thông báo hay địa chỉ trang.
    raw = f"{a.catalog_id}|{a.published_ms}|{title}"
    return NewsItem(hashlib.sha256(raw.encode()).hexdigest()[:40], title,
                    clean(a.body[:_MAX_BODY], MAX_SUMMARY), None, at,
                    clean(a.catalog, MAX_CATEGORY) or None)


class AnnouncementFeed:
    """``allowed``: khóa đã kiểm và không có quyền thừa; hỏi lại cả trong lúc đang nghe."""

    def __init__(self, listen: Listen, store: NewsStore, *, allowed: Callable[[], bool],
                 sync_time: Callable[[], object], clock: Clock = utcnow,
                 close: Callable[[], None] | None = None) -> None:
        self._listen, self._store, self._allowed = listen, store, allowed
        self._sync, self._clock, self._close = sync_time, clock, close
        self._lock = threading.Lock()
        self._status, self._error = AnnouncementStatus.WAITING_KEY, None
        self._since: datetime | None = None
        self._beat_at: datetime | None = None
        self._waiting: deque[NewsItem] = deque()
        self._save_at: datetime | None = None
        self._failures = 0
        self._next_at: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def view(self) -> AnnouncementView:
        """Tính lúc đọc: luồng nền chết hay máy ngủ thì tự thành ``DOWN``."""
        S, now = AnnouncementStatus, self._clock()
        with self._lock:
            status, since, error = self._status, self._since, self._error
            beat, unsaved = self._beat_at, len(self._waiting)
        if status is S.LISTENING and (
                beat is None or not timedelta(0) <= now - beat <= ALIVE):
            status, error = S.DOWN, "NO_BEAT"
        return AnnouncementView(status, since if status is S.LISTENING else None,
                                None if status is S.LISTENING else error, unsaved)

    def _set(self, status: AnnouncementStatus, error: str | None = None) -> None:
        with self._lock:
            if status is not self._status:
                log.info("kênh thông báo Binance", extra={"state": status.value, "error": error})
            self._status, self._error = status, error
            if status is not AnnouncementStatus.LISTENING:
                self._since = None

    # --- trong lúc nghe -----------------------------------------------------------------------

    def _hear(self, a: Announcement) -> None:
        item = to_item(a, self._clock())
        if item is None:
            log.warning("thông báo Binance không có tiêu đề", extra={"catalog": a.catalog_id})
            return
        with self._lock:
            if len(self._waiting) >= MAX_WAITING:
                self._waiting.popleft()
                log.error("bỏ một thông báo Binance vì DB hỏng quá lâu")
            self._waiting.append(item)
        self._save()

    def _beat(self, heard: Heard) -> bool:
        now = self._clock()
        if heard.pongs:  # sàn đã đáp lại ít nhất một lần
            with self._lock:
                self._beat_at, first = now, self._since is None
                if first:
                    self._since = now
            self._set(AnnouncementStatus.LISTENING)
        self._save()
        return not self._stop.is_set() and self._allowed()

    def _save(self) -> None:
        """Ghi những gì còn chờ. DB hỏng → giữ lại, 10 giây sau thử tiếp. Lúc biết = lúc ghi được:
        ghi lùi về lúc nhận thì bộ quét sự kiện đã đi qua lúc đó và ``ct-replay`` sẽ lệch."""
        now = self._clock()
        if self._save_at is not None and now < self._save_at:
            return
        while self._waiting:
            try:
                self._store.write(OfficialSource.BINANCE_NEWS, [self._waiting[0]], self._clock())
            except Exception as e:  # noqa: BLE001 — mất một thông báo là mất hẳn
                log.error("chưa ghi được thông báo Binance", extra={"error_type": type(e).__name__})
                self._save_at = now + SAVE_RETRY
                return
            with self._lock:
                self._waiting.popleft()
        self._save_at = None

    # --- luồng nền ----------------------------------------------------------------------------

    def run_due(self) -> None:
        """Nối và nghe nếu đến hạn. Không ném lỗi."""
        S = AnnouncementStatus
        self._save()
        if not self._allowed():
            self._set(S.WAITING_KEY)
            return
        now = self._clock()
        if self._next_at is not None and now < self._next_at:
            return
        self._set(S.CONNECTING, self._error)
        code = None
        try:
            self._sync()
            self._listen(seconds=SESSION.total_seconds(), on_news=self._hear, beat=self._beat)
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết
            code = str(e) if isinstance(e, (AnnouncementError, GatewayError)) else type(e).__name__
        since, end = self._since, self._clock()
        if code is None:
            self._failures, self._next_at = 0, None
            self._set(S.CONNECTING)
            return
        if since is not None and end - since >= STEADY:
            self._failures = 0
        wait = min(BASE_RETRY * 2 ** min(self._failures, 10), MAX_RETRY)
        self._failures, self._next_at = self._failures + 1, end + wait
        log.warning("mất kênh thông báo Binance", extra={"error": code,
                                                         "retry_s": wait.total_seconds()})
        self._set(S.DOWN, code[:64])

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_due()
            except Exception as e:  # noqa: BLE001 — ``allowed`` hỏng cũng không được chết luồng
                log.error("kênh thông báo Binance lỗi", extra={"error_type": type(e).__name__})
            self._stop.wait(_TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="ct-announcements")
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if self._close is not None:
            self._close()
