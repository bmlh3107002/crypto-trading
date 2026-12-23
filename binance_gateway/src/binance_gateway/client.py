"""Client REST Binance — **CHỈ ĐỌC** ở GĐ0 (BNG-01).

- Chỉ có phương thức GET, chỉ tới các đường dẫn trong ``READ_ONLY_PATHS``. Endpoint gửi / sửa /
  hủy lệnh, đổi đòn bẩy, margin, listenKey **không có ở đây** (GĐ9, review riêng); test quét mã
  nguồn để chắc chắn.
- Mọi request đi qua ``RateGuard`` (weight, 429, 418). Request SIGNED cần ``ServerClock`` đã đồng
  bộ, nếu không → không ký, không gửi.
- Lỗi chỉ mang mã ngắn; log chỉ ghi đường dẫn (không query string), mã HTTP, mã lỗi.
- Khóa nhận qua đối tượng có ``reveal()`` (``Secret`` của backend) — gateway không giữ chuỗi khóa
  lâu hơn lúc dựng request.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from binance_gateway.clock import ServerClock
from binance_gateway.errors import (
    BINANCE_CODES,
    ForbiddenEndpointError,
    GatewayError,
    IpBannedError,
    RateLimitedError,
)
from binance_gateway.ratelimit import RateGuard
from binance_gateway.signing import signed_query

log = logging.getLogger("binance_gateway")

#: Đường dẫn được phép (GĐ0) → weight (đo thật 2026-12-15: time 1, exchangeInfo 1;
#: apiRestrictions 1 theo tài liệu).
READ_ONLY_PATHS: dict[str, int] = {
    "/fapi/v1/time": 1,
    "/fapi/v1/exchangeInfo": 1,
    "/sapi/v1/account/apiRestrictions": 1,
    "/sapi/v1/system/status": 1,  # công khai, không cần khóa (gọi thật 2026-12-22)
    # Không tính vào weight phút; sàn giới hạn riêng theo IP (tài liệu đọc 2026-12-22):
    # fundingRate + fundingInfo 500 lần / 5 phút (limit > 200: 100 lần), /futures/data 1.000 lần.
    "/fapi/v1/fundingRate": 0,
    "/fapi/v1/fundingInfo": 0,
    "/futures/data/openInterestHist": 0,
    "/futures/data/globalLongShortAccountRatio": 0,
    "/futures/data/topLongShortAccountRatio": 0,
    "/futures/data/topLongShortPositionRatio": 0,
    "/fapi/v1/klines": 10,  # mức cao nhất; weight thật theo ``limit`` (``klines_weight``)
}
#: Khung nến được phép; đều căn theo UTC trên Binance. 5m chỉ để canh biến động mạnh (FAST-04).
KLINE_INTERVALS = ("5m", "1h", "4h", "1d")
MAX_KLINES = 1500
#: Thống kê theo giờ → đường dẫn.
FUTURES_STATS = {
    "OPEN_INTEREST": "/futures/data/openInterestHist",
    "GLOBAL_ACCOUNT": "/futures/data/globalLongShortAccountRatio",
    "TOP_ACCOUNT": "/futures/data/topLongShortAccountRatio",
    "TOP_POSITION": "/futures/data/topLongShortPositionRatio",
}
_SYMBOL = re.compile(r"[A-Z0-9]{2,20}")


def _check_range(symbol: object, start_ms: object, end_ms: object, limit: object,
                 max_limit: int) -> None:
    if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
        raise ValueError("symbol không hợp lệ")
    for v in (start_ms, end_ms, limit):
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError("start_ms / end_ms / limit phải là số nguyên không âm")
    if start_ms > end_ms or not 1 <= limit <= max_limit:
        raise ValueError("khoảng thời gian hoặc limit không hợp lệ")


def klines_weight(limit: int) -> int:
    """Weight của ``/fapi/v1/klines`` (đo thật 2026-12-22: 99 → 1, 499 → 2, 1000 → 5, 1500 → 10;
    ranh giới giữa các mức theo tài liệu Binance)."""
    if limit < 100:
        return 1
    if limit < 500:
        return 2
    return 5 if limit <= 1000 else 10


DEFAULT_TIMEOUT = httpx.Timeout(10.0)


class Revealable(Protocol):
    def reveal(self) -> str: ...


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _error_text(resp: httpx.Response) -> str:
    """``msg`` của phản hồi lỗi. Không bao giờ ném lỗi: nội dung lạ vẫn phải ghi nhận lệnh cấm."""
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001 — JSON hỏng, sai bảng mã, lồng quá sâu...
        return ""
    msg = data.get("msg") if isinstance(data, dict) else None
    return msg if isinstance(msg, str) else ""


class BinanceReadClient:
    def __init__(
        self,
        base_url: str,
        *,
        guard: RateGuard,
        server_clock: ServerClock,
        clock: Callable[[], datetime] = _utcnow,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("base_url phải là https")
        self.base_url = base_url.rstrip("/")
        self.guard = guard
        self.server_clock = server_clock
        self._clock = clock
        self._http = httpx.Client(base_url=self.base_url, timeout=DEFAULT_TIMEOUT,
                                  transport=transport, follow_redirects=False)

    def close(self) -> None:
        self._http.close()

    # --- lõi ----------------------------------------------------------------------------------

    def _get(self, path: str, *, query: str = "", headers: dict[str, str] | None = None,
             weight: int | None = None) -> Any:
        if path not in READ_ONLY_PATHS:
            raise ForbiddenEndpointError("ENDPOINT_NOT_ALLOWED")
        weight = READ_ONLY_PATHS[path] if weight is None else weight
        self.guard.before_request(weight)
        url = f"{path}?{query}" if query else path
        try:
            resp = self._http.get(url, headers=headers)
        except httpx.TimeoutException:
            log.warning("binance GET %s lỗi", path, extra={"error": "TIMEOUT"})
            raise GatewayError("TIMEOUT") from None
        except httpx.HTTPError:
            log.warning("binance GET %s lỗi", path, extra={"error": "NETWORK_ERROR"})
            raise GatewayError("NETWORK_ERROR") from None
        self.guard.after_response(resp.status_code, resp.headers,
                                  _error_text(resp) if resp.status_code == 418 else "")
        log.info("binance GET %s %s", path, resp.status_code)
        if resp.status_code == 418:
            raise IpBannedError("IP_BANNED", http_status=418)
        if resp.status_code == 429:
            raise RateLimitedError("RATE_LIMITED", http_status=429)
        try:
            data = resp.json()
        except ValueError:
            raise GatewayError("BAD_JSON", http_status=resp.status_code) from None
        if resp.status_code != 200:
            bcode = data.get("code") if isinstance(data, dict) else None
            if isinstance(bcode, bool) or not isinstance(bcode, int):
                bcode = None
            code = BINANCE_CODES.get(bcode, f"BINANCE_{bcode}" if bcode is not None
                                     else f"HTTP_{resp.status_code}")
            raise GatewayError(code, http_status=resp.status_code, binance_code=bcode)
        return data

    def _signed_get(self, path: str, api_key: Revealable, api_secret: Revealable,
                    params: Sequence[tuple[str, str | int]] = ()) -> Any:
        ts = self.server_clock.timestamp_ms()  # ClockNotSyncedError nếu chưa đồng bộ
        query = signed_query(params, timestamp_ms=ts, secret=api_secret.reveal())
        return self._get(path, query=query, headers={"X-MBX-APIKEY": api_key.reveal()})

    # --- endpoint -----------------------------------------------------------------------------

    def sync_time(self) -> int | None:
        """Gọi ``/fapi/v1/time``, ghi số đo lệch giờ. Trả ``serverTime`` hoặc ``None`` nếu hỏng."""
        t0 = self._clock()
        try:
            data = self._get("/fapi/v1/time")
        except GatewayError:
            self.server_clock.record(t0, None, self._clock())
            raise
        t1 = self._clock()
        st = data.get("serverTime") if isinstance(data, dict) else None
        return st if self.server_clock.record(t0, st, t1) is not None else None

    def exchange_info(self) -> dict[str, Any]:
        data = self._get("/fapi/v1/exchangeInfo")
        if not isinstance(data, dict) or not isinstance(data.get("symbols"), list):
            raise GatewayError("BAD_EXCHANGE_INFO")
        self.guard.learn_limits(data.get("rateLimits"))
        return data

    def klines(self, symbol: str, interval: str, *, start_ms: int, end_ms: int,
               limit: int = 1000) -> list[Any]:
        """``GET /fapi/v1/klines`` (công khai, không cần khóa): nến có ``openTime`` trong
        ``[start_ms, end_ms]``, cũ → mới. Trả **nguyên văn** từng dòng (giá là chuỗi, không qua
        float). Có thể kèm nến **chưa đóng**: bên gọi phải lọc theo giờ server."""
        _check_range(symbol, start_ms, end_ms, limit, MAX_KLINES)
        if interval not in KLINE_INTERVALS:
            raise ValueError("khung nến không được phép")
        data = self._get("/fapi/v1/klines", weight=klines_weight(limit), query=(
            f"symbol={symbol}&interval={interval}&startTime={start_ms}&endTime={end_ms}"
            f"&limit={limit}"))
        if not isinstance(data, list) or len(data) > limit:
            raise GatewayError("BAD_KLINES")
        return data

    def _rows(self, path: str, query: str, code: str) -> list[Any]:
        data = self._get(path, query=query)
        if not isinstance(data, list):
            raise GatewayError(code)
        return data

    def funding_info(self) -> list[Any]:
        """``GET /fapi/v1/fundingInfo``: chu kỳ + trần / sàn funding của các cặp."""
        return self._rows("/fapi/v1/fundingInfo", "", "BAD_FUNDING_INFO")

    def funding_rates(self, symbol: str, *, start_ms: int, end_ms: int,
                      limit: int = 1000) -> list[Any]:
        """``GET /fapi/v1/fundingRate``: funding đã thu, cũ → mới."""
        _check_range(symbol, start_ms, end_ms, limit, 1000)
        return self._rows("/fapi/v1/fundingRate",
                          f"symbol={symbol}&startTime={start_ms}&endTime={end_ms}&limit={limit}",
                          "BAD_FUNDING")

    def futures_stats(self, kind: str, symbol: str, *, start_ms: int, end_ms: int,
                      limit: int = 500) -> list[Any]:
        """Thống kê theo giờ (``FUTURES_STATS``). Sàn chỉ giữ 30 ngày; xa hơn → lỗi -1130."""
        if kind not in FUTURES_STATS:
            raise ValueError("loại thống kê không được phép")
        _check_range(symbol, start_ms, end_ms, limit, 500)
        return self._rows(FUTURES_STATS[kind],
                          f"symbol={symbol}&period=1h&startTime={start_ms}&endTime={end_ms}"
                          f"&limit={limit}", "BAD_STATS")

    def system_maintenance(self) -> bool:
        """``GET /sapi/v1/system/status`` (công khai). ``True`` = sàn đang bảo trì hệ thống. Giá
        trị khác 0 / 1 → lỗi, không coi là bình thường."""
        data = self._get("/sapi/v1/system/status")
        status = data.get("status") if isinstance(data, dict) else None
        if isinstance(status, bool) or status not in (0, 1):
            raise GatewayError("BAD_SYSTEM_STATUS")
        return status == 1

    def api_restrictions(self, api_key: Revealable, api_secret: Revealable) -> dict[str, Any]:
        """``GET /sapi/v1/account/apiRestrictions`` (SIGNED). Chỉ gọi trên host có ``/sapi``."""
        data = self._signed_get("/sapi/v1/account/apiRestrictions", api_key, api_secret)
        if not isinstance(data, dict):
            raise GatewayError("BAD_API_RESTRICTIONS")
        return data
