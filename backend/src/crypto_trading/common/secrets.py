"""Giữ giá trị bí mật trong bộ nhớ mà không tự lộ ra (SEC-03).

Nguồn: gold_trading@72b7dd2 ``ingestion/api_keys.py`` (``ApiKey``, ``error_code_for_*``), tổng quát
thành ``Secret`` dùng cho khóa Binance, mật khẩu băm, listenKey.

- In / ``repr`` / f-string / ``str`` / JSON đều ra ``***``; chỉ ``reveal()`` lấy giá trị thật.
- Không tuần tự hóa được (pickle, ``copy`` vẫn được vì là cùng tiến trình).
- Tạo ``Secret`` là tự đăng ký với bộ che log.
- Lỗi khi gọi dịch vụ ngoài chỉ đổi thành **mã ngắn** dựa vào loại lỗi / mã HTTP, không bao giờ dùng
  thông điệp gốc (có thể chứa URL kèm chữ ký / khóa).
"""

from __future__ import annotations

import re

from crypto_trading.ops.logging import register_secret


class Secret:
    __slots__ = ("_name", "_value")

    def __init__(self, name: str, value: str) -> None:
        if not isinstance(value, str) or not value:
            raise ValueError(f"bí mật {name} rỗng")
        register_secret(value)
        self._name = name
        self._value = value

    @property
    def name(self) -> str:
        return self._name

    def reveal(self) -> str:
        """Giá trị thật — chỉ dùng đúng lúc dựng request / so mật khẩu."""
        return self._value

    def __repr__(self) -> str:
        return f"Secret({self._name}, ***)"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return repr(self)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and (other._name, other._value) == (
            self._name, self._value)

    def __hash__(self) -> int:
        return hash((self._name, self._value))

    def __reduce__(self):
        raise TypeError("Secret không được tuần tự hóa")


def error_code_for_http(status: int) -> str:
    """HTTP status → mã ngắn. 418 (Binance cấm IP) và 429 (quá giới hạn) có mã riêng."""
    if status == 401:
        return "AUTH_FAILED"
    if status == 403:
        return "FORBIDDEN"
    if status == 404:
        return "NOT_FOUND"
    if status == 418:
        return "IP_BANNED"
    if status == 429:
        return "RATE_LIMITED"
    if 400 <= status <= 599:
        return f"HTTP_{status}"
    return "HTTP_UNEXPECTED"


_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def error_code_for_exception(exc: BaseException) -> str:
    """Ngoại lệ → mã ngắn chỉ dựa vào **loại** lỗi (tên lớp), không đọc thông điệp."""
    if isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__:
        return "TIMEOUT"
    if isinstance(exc, ConnectionError) or type(exc).__name__ in ("ConnectError", "NetworkError"):
        return "NETWORK_ERROR"
    name = _CAMEL.sub("_", type(exc).__name__).upper()
    name = re.sub(r"[^A-Z0-9_]", "_", name).strip("_") or "ERROR"
    if not name[0].isalpha():
        name = "E_" + name
    return name[:64]
