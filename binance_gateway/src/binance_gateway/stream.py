"""Luồng WebSocket thị trường công khai — **CHỈ NHẬN** (ING-05, ING-07).

Binance tách đường dẫn (tài liệu "WebSocket Change Notice" + gọi thật 2026-12-22): ``/public`` cho
sổ lệnh (``depth``), ``/market`` cho ``kline`` / ``markPrice``. Đường dẫn cũ không tách **vẫn nối
được nhưng im lặng không gửi** ``kline`` / ``markPrice`` → không bao giờ coi "đã nối" là "có dữ
liệu": theo dõi từng luồng, luồng nào im quá ``silent_after`` giây thì nối lại.

- Không gửi gì lên sàn (đăng ký nằm trong URL). Không khóa, không listenKey.
- Sàn cắt kết nối ở mốc 24 giờ → chủ động nối lại trước (``max_age``).
- Lỗi → lùi 1 s nhân đôi, trần 60 s; chỉ về 1 s sau khi đã chạy ổn ``STABLE_AFTER`` giây.
- Bắt tay trả **418** → gọi ``on_ban`` và **dừng hẳn**; 429 → lùi thẳng 15 phút.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any

from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect as ws_connect

log = logging.getLogger("binance_gateway.stream")

ROUTES = ("public", "market")
_STREAM = re.compile(r"[a-z0-9]{2,20}@(kline_(1h|4h|1d)|markPrice@1s|depth5@500ms)")
MAX_AGE = 23 * 3600.0
SILENT_AFTER = 30.0
STABLE_AFTER = 60.0
BASE_BACKOFF, MAX_BACKOFF, RATE_LIMIT_BACKOFF = 1.0, 60.0, 900.0
_POLL = 1.0
_MAX_SIZE = 1 << 20


@dataclass(frozen=True)
class StreamState:
    connected: bool = False
    connects: int = 0
    error: str | None = None
    banned: bool = False


class _Reconnect(Exception):
    """Kết nối còn sống nhưng phải thay (luồng im, sắp 24 giờ). Mang mã ngắn."""


class MarketStream:
    def __init__(self, base_url: str, route: str, streams: Iterable[str],
                 on_message: Callable[[str, dict[str, Any]], None], *,
                 on_ban: Callable[[], None] | None = None, max_age: float = MAX_AGE,
                 silent_after: float = SILENT_AFTER, connect: Callable[..., Any] = ws_connect,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.streams = tuple(streams)
        if not base_url.startswith("wss://"):
            raise ValueError("base_url phải là wss")
        if route not in ROUTES or not self.streams \
                or not all(_STREAM.fullmatch(s) for s in self.streams):
            raise ValueError("đường dẫn / luồng không được phép")
        self.url = f"{base_url.rstrip('/')}/{route}/stream?streams={'/'.join(self.streams)}"
        self.route = route
        self._on_message, self._on_ban = on_message, on_ban
        self._max_age, self._silent_after = max_age, silent_after
        self._connect, self._now = connect, monotonic
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._failures = 0
        self.state = StreamState()

    # --- một kết nối ---------------------------------------------------------------------------

    def _session(self) -> None:
        with self._connect(self.url, open_timeout=10, close_timeout=2, max_size=_MAX_SIZE) as ws:
            began = self._now()
            last = dict.fromkeys(self.streams, began)
            waiting = set(self.streams)  # luồng chưa có tin nào từ lúc nối
            self.state = replace(self.state, connected=True, connects=self.state.connects + 1)
            log.info("websocket đã nối", extra={"route": self.route})
            while not self._stop.is_set():
                try:
                    raw = ws.recv(timeout=_POLL)
                except TimeoutError:
                    raw = None
                now = self._now()
                if raw is not None:
                    stream = self._dispatch(raw)
                    if stream is not None:
                        last[stream] = now
                        waiting.discard(stream)
                        # Hết lỗi khi MỌI luồng đã có dữ liệu — không phải khi vừa nối được.
                        if not waiting and self.state.error is not None:
                            self.state = replace(self.state, error=None)
                if now - min(last.values()) > self._silent_after:
                    raise _Reconnect("STREAM_SILENT")
                if now - began >= STABLE_AFTER:
                    self._failures = 0
                if now - began > self._max_age:
                    raise _Reconnect("MAX_AGE")

    def _dispatch(self, raw: Any) -> str | None:
        """Tin hợp lệ → chuyển cho bên nhận, trả tên luồng. Tin lạ / hỏng → bỏ, coi như không có
        (luồng chỉ toàn tin hỏng sẽ bị tính là im)."""
        try:
            m = json.loads(raw)
            stream, data = m["stream"], m["data"]
        except (ValueError, TypeError, KeyError):
            return None
        if stream not in self.streams or not isinstance(data, dict):
            return None
        try:
            self._on_message(stream, data)
        except Exception as e:  # noqa: BLE001 — một tin hỏng không được làm đứt luồng
            log.warning("bỏ tin websocket", extra={"stream": stream, "error": type(e).__name__})
            return None
        return stream

    # --- vòng nối lại ----------------------------------------------------------------------------

    def run_once(self) -> float | None:
        """Chạy một kết nối tới khi hỏng. Trả số giây chờ trước lần nối sau; ``None`` = dừng hẳn."""
        try:
            self._session()
            return None  # được yêu cầu dừng
        except _Reconnect as e:
            code = str(e)
        except InvalidStatus as e:
            status = e.response.status_code
            code = f"HTTP_{status}"
            if status == 418:
                self.state = replace(self.state, connected=False, error="IP_BANNED", banned=True)
                log.critical("websocket: sàn trả 418, dừng hẳn", extra={"route": self.route})
                if self._on_ban is not None:
                    self._on_ban()
                return None
            if status == 429:
                self._failures += 1
                self.state = replace(self.state, connected=False, error=code)
                return RATE_LIMIT_BACKOFF
        except Exception as e:  # noqa: BLE001 — mạng đứt dưới nhiều dạng lỗi
            code = type(e).__name__
        self.state = replace(self.state, connected=False, error=code)
        if self._stop.is_set():
            return None
        if code == "MAX_AGE":
            self.state = replace(self.state, error=None)
            log.info("websocket thay kết nối trước mốc 24 giờ", extra={"route": self.route})
            return 0.0
        self._failures += 1
        wait = min(BASE_BACKOFF * 2 ** min(self._failures - 1, 10), MAX_BACKOFF)
        log.warning("websocket đứt", extra={"route": self.route, "error": code, "retry_s": wait})
        return wait

    def _loop(self) -> None:
        while not self._stop.is_set():
            wait = self.run_once()
            if wait is None:
                return
            self._stop.wait(wait)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name=f"ct-ws-{self.route}",
                                            daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
