"""Kênh thông báo chính thức của Binance — **CHỈ NHẬN** (ING-11, DEC-18).

Tài liệu "Announcements" (developers.binance.com, đọc 2026-12-25): WebSocket
``wss://api.binance.com/sapi/wss``, khóa ở header ``X-MBX-APIKEY``, tham số ``random``,
``recvWindow``, ``timestamp``, ``topic`` + ``signature``; phải tự gửi PING mỗi 30 giây; ngắt nối lại
nhiều lần có thể bị cấm IP.

Đăng ký bằng ``topic`` trong URL. Tài liệu chỉ hứa lời đáp ``SUCCESS`` cho lệnh ``SUBSCRIBE`` gửi
sau khi nối; package này **không gửi gì** (``test_source_uses_only_get``) nên không có lời đáp đó.
Chạy bằng khóa thật 2026-12-25: sàn giữ kết nối, đáp PING, không xác nhận gì. Bằng chứng đã đăng ký
là nhận được một thông báo.

Tài liệu có hai chỗ nói khác nhau về chuỗi để ký: xếp tham số theo tên, hoặc theo đúng thứ tự trong
URL. Ở đây URL **đã xếp theo tên** nên hai cách ra cùng một chữ ký.

Một lần gọi ``listen`` là một kết nối, hỏng thì **không tự nối lại**: bên gọi quyết định nhịp.
"""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect as ws_connect

from binance_gateway.clock import ServerClock
from binance_gateway.ratelimit import RateGuard
from binance_gateway.signing import sign

TOPIC = "com_announcement_en"
PATH = "/sapi/wss"
RECV_WINDOW_MS = 30_000
PING_EVERY = 25.0
_POLL = 1.0
_MAX_SIZE = 1 << 20


class Revealable(Protocol):
    def reveal(self) -> str: ...


class AnnouncementError(Exception):
    """Mang mã ngắn, không bao giờ có URL (URL chứa chữ ký). ``said``: các tin sàn đã gửi trước khi
    hỏng. Khóa sai thì sàn vẫn nhận kết nối, gửi lý do ("Invalid Api-Key ID.") rồi mới đóng."""

    def __init__(self, code: str, said: tuple[str, ...] = ()) -> None:
        super().__init__(code)
        self.said = said


@dataclass(frozen=True)
class Announcement:
    """Chữ gốc của sàn, chưa làm sạch."""
    catalog_id: int
    catalog: str
    published_ms: int
    title: str
    body: str


@dataclass(frozen=True)
class Heard:
    """``confirmed``: sàn trả lời đã đăng ký xong. ``pongs``: số lần sàn đáp lại PING, bằng chứng
    kết nối còn sống khi không có thông báo nào. ``other``: tin không hiểu được."""
    confirmed: bool = False
    pongs: int = 0
    received: int = 0
    other: tuple[str, ...] = ()


def signed_url(base_url: str, secret: str, timestamp_ms: int, nonce: str) -> str:
    if not base_url.startswith("wss://"):
        raise ValueError("base_url phải là wss")
    params = {"random": nonce, "recvWindow": RECV_WINDOW_MS, "timestamp": timestamp_ms,
              "topic": TOPIC}
    payload = urlencode(sorted(params.items()))
    return f"{base_url.rstrip('/')}{PATH}?{payload}&signature={sign(payload, secret)}"


def parse(message: dict[str, Any]) -> Announcement | None:
    """``None`` = không phải thông báo, hoặc thiếu trường. Không đoán phần thiếu."""
    if message.get("type") != "DATA" or message.get("topic") != TOPIC:
        return None
    try:
        d = json.loads(message["data"])
        got = Announcement(d["catalogId"], d["catalogName"], d["publishDate"], d["title"],
                           d.get("body") or "")
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    ints = (got.catalog_id, got.published_ms)
    texts = (got.catalog, got.title, got.body)
    if any(type(x) is not int or x <= 0 for x in ints) or not all(
            isinstance(x, str) for x in texts) or not got.title.strip():
        return None
    return got


def _confirms(message: dict[str, Any]) -> bool:
    return (message.get("type"), message.get("subType"), message.get("data")) == (
        "COMMAND", "SUBSCRIBE", "SUCCESS")


def _refusal(e: InvalidStatus) -> str:
    """``HTTP_401`` hoặc ``HTTP_400_-2015`` nếu sàn kèm mã lỗi."""
    code = f"HTTP_{e.response.status_code}"
    try:
        inner = json.loads(getattr(e.response, "body", None) or b"")["code"]
    except (ValueError, TypeError, KeyError):
        return code
    return f"{code}_{inner}" if type(inner) is int else code


def listen(base_url: str, api_key: Revealable, api_secret: Revealable, *, clock: ServerClock,
           guard: RateGuard, seconds: float, on_news: Callable[[Announcement], None],
           connect: Callable[..., Any] = ws_connect,
           monotonic: Callable[[], float] = time.monotonic,
           beat: Callable[[Heard], bool] | None = None) -> Heard:
    """Nghe ``seconds`` giây rồi thôi. ``beat``: gọi khoảng mỗi giây với những gì đã nghe được tới
    lúc đó, trả ``False`` thì thôi nghe. Không nối được, mất kết nối, sàn không đáp PING →
    ``AnnouncementError``. Bị cấm IP hoặc đang phải lùi (``guard``) thì không nối."""
    guard.before_request()
    url = signed_url(base_url, api_secret.reveal(), clock.timestamp_ms(), secrets.token_hex(16))
    heard = Heard()
    try:
        with connect(url, additional_headers={"X-MBX-APIKEY": api_key.reveal()}, open_timeout=10,
                     close_timeout=2, max_size=_MAX_SIZE, ping_interval=None) as ws:
            began = pinged = monotonic()
            pong = ws.ping(b"")
            while (now := monotonic()) - began < seconds:
                if pong is not None and pong.is_set():
                    heard, pong = _with(heard, pongs=heard.pongs + 1), None
                if beat is not None and not beat(heard):
                    return heard
                if now - pinged >= PING_EVERY:
                    if pong is not None:
                        raise AnnouncementError("NO_PONG", heard.other)
                    pong, pinged = ws.ping(b""), now
                try:
                    raw = ws.recv(timeout=_POLL)
                except TimeoutError:
                    continue
                heard = _take(raw, heard, on_news)
            if pong is not None and pong.is_set():
                heard = _with(heard, pongs=heard.pongs + 1)
    except InvalidStatus as e:
        if e.response.status_code in (418, 429):
            guard.after_response(e.response.status_code, dict(getattr(e.response, "headers", {})))
        raise AnnouncementError(_refusal(e)) from None
    except AnnouncementError:
        raise
    except Exception as e:  # noqa: BLE001 — mạng đứt dưới nhiều dạng lỗi; chữ lỗi có thể chứa URL
        raise AnnouncementError(type(e).__name__, heard.other) from None
    return heard


def _with(h: Heard, **change: Any) -> Heard:
    return Heard(**(vars(h) | change))


def _take(raw: Any, heard: Heard, on_news: Callable[[Announcement], None]) -> Heard:
    try:
        message = json.loads(raw)
    except (ValueError, TypeError):
        message = None
    if isinstance(message, dict):
        if (news := parse(message)) is not None:
            on_news(news)
            return _with(heard, received=heard.received + 1)
        if _confirms(message):
            return _with(heard, confirmed=True)
    return _with(heard, other=(*heard.other, str(raw)[:200])[-5:])
