"""Gọi Telegram Bot API (NTF-01). Backend chỉ dùng ``sendMessage``; test quét mã nguồn.

Tài liệu https://core.telegram.org/bots/api (đọc 2026-12-23): token nằm **trong đường dẫn** →
không bao giờ ghi URL, thông điệp lỗi của ``httpx`` hay nội dung trả lời; chỉ mã ngắn. 429 mang
``parameters.retry_after`` (giây). Tin dài tối đa 4096 ký tự; một chat không quá 1 tin / giây.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

import httpx

from crypto_trading.common.secrets import Secret, error_code_for_http

log = logging.getLogger("crypto_trading.telegram")

#: Cố định trong code: không biến môi trường nào chuyển được token sang máy chủ khác.
BASE_URL = "https://api.telegram.org"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
#: ``httpx`` chỉ giới hạn từng lần đọc; trả lời nhỏ giọt có thể treo mãi.
MAX_TIME = 20.0
MAX_BYTES = 64 * 1024
MAX_TEXT = 4096
#: 429 không kèm số giây.
DEFAULT_WAIT = 30.0
MAX_WAIT = 24 * 3600.0


@dataclass(frozen=True)
class Outcome:
    """``message_id`` khác ``None`` ⇔ Telegram xác nhận đã nhận. ``uncertain``: không biết tin đã
    tới hay chưa. ``wait``: Telegram bảo chờ bao nhiêu giây."""
    message_id: int | None = None
    error: str | None = None
    uncertain: bool = False
    wait: float | None = None

    @property
    def ok(self) -> bool:
        return self.message_id is not None


def clip(text: str, limit: int = MAX_TEXT) -> str:
    """Cắt theo cách Telegram đếm (đơn vị UTF-16: một biểu tượng tính 2)."""
    raw = text.encode("utf-16-le", "replace")
    if len(raw) <= 2 * limit:
        return raw.decode("utf-16-le")
    return raw[:2 * (limit - 1)].decode("utf-16-le", "ignore") + "…"


def _retry_after(data: object, headers: httpx.Headers) -> float:
    p = data.get("parameters") if isinstance(data, dict) else None
    v = p.get("retry_after") if isinstance(p, dict) else None
    if isinstance(v, bool) or not isinstance(v, int):
        raw = headers.get("retry-after", "")
        v = int(raw) if raw.isascii() and raw.isdigit() else 0
    return min(float(v), MAX_WAIT) if v > 0 else DEFAULT_WAIT


class TelegramClient:
    def __init__(self, token: Secret, chat_id: Secret, *, base_url: str = BASE_URL,
                 timeout: httpx.Timeout = TIMEOUT, max_time: float = MAX_TIME) -> None:
        self._token, self._chat_id = token, int(chat_id.reveal())
        self._base, self._max_time = base_url, max_time
        self._http = httpx.Client(timeout=timeout, follow_redirects=False)

    def send(self, text: str, *, silent: bool = False) -> Outcome:
        """Gửi một tin tới đúng chat đã cấu hình, dòng đầu in đậm. Không ném lỗi.

        In đậm bằng ``entities``, không bằng Markdown / HTML: ký tự lạ trong tin không làm hỏng định
        dạng. Telegram vẫn chê thì gửi lại bản chữ thường: thà mất chữ đậm còn hơn mất cảnh báo."""
        text = clip(text)
        body = {"chat_id": self._chat_id, "text": text, "disable_notification": silent,
                "link_preview_options": {"is_disabled": True}}
        head = len(text.split("\n", 1)[0].encode("utf-16-le")) // 2
        got = self._call(body | {"entities": [{"type": "bold", "offset": 0, "length": head}]})
        return self._call(body) if got.error == "BAD_REQUEST" else got

    def _call(self, body: dict) -> Outcome:
        try:
            status, headers, raw = self._post(body)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            return Outcome(error="CONNECT_FAILED")  # chưa gửi được byte nào
        except (httpx.TimeoutException, TimeoutError):
            return Outcome(error="TIMEOUT", uncertain=True)
        except (httpx.HTTPError, OSError) as e:  # thông điệp có URL kèm token: chỉ giữ tên lớp
            return Outcome(error=type(e).__name__[:64], uncertain=True)
        except Exception as e:  # noqa: BLE001 — lỗi lúc dựng request, chưa gửi
            log.error("không dựng được tin", extra={"error_type": type(e).__name__})
            return Outcome(error="SEND_BUG")
        return self._read(status, headers, raw)

    def _post(self, body: dict) -> tuple[int, httpx.Headers, bytes]:
        end, raw = time.monotonic() + self._max_time, bytearray()
        url = f"{self._base}/bot{self._token.reveal()}/sendMessage"
        with self._http.stream("POST", url, json=body) as r:
            for chunk in r.iter_bytes():
                raw += chunk
                if len(raw) > MAX_BYTES or time.monotonic() > end:
                    raise TimeoutError
            return r.status_code, r.headers, bytes(raw)

    def _read(self, status: int, headers: httpx.Headers, raw: bytes) -> Outcome:
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if status == 200:
            m = data.get("result") if isinstance(data, dict) and data.get("ok") is True else None
            mid = m.get("message_id") if isinstance(m, dict) else None
            chat = m.get("chat") if isinstance(m, dict) else None
            if isinstance(mid, bool) or not isinstance(mid, int) \
                    or not isinstance(chat, dict) or chat.get("id") != self._chat_id:
                return Outcome(error="BAD_RESPONSE", uncertain=True)
            return Outcome(message_id=mid)
        if status == 429:
            return Outcome(error="RATE_LIMITED", wait=_retry_after(data, headers))
        if status == 400:
            why = data.get("description") if isinstance(data, dict) else None
            gone = isinstance(why, str) and "chat not found" in why.lower()
            return Outcome(error="CHAT_NOT_FOUND" if gone else "BAD_REQUEST")
        if status == 404:
            return Outcome(error="AUTH_FAILED")  # Telegram trả 404 khi đường dẫn có token lạ
        # 5xx: máy chủ hỏng giữa chừng, tin có thể đã đi.
        return Outcome(error=error_code_for_http(status), uncertain=status >= 500)

    def close(self) -> None:
        self._http.close()
