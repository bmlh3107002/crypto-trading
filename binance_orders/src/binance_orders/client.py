"""Client gửi lệnh — **CHỈ SÀN DEMO** (DEC-79).

- Địa chỉ sàn ghi cứng ở ``DEMO_HOST``; không có tham số, biến môi trường hay lớp con nào đổi được.
  Ngay trước khi gửi còn so lại địa chỉ thật của request. Test quét mã nguồn tìm địa chỉ sàn thật.
- Chỉ các cặp (phương thức, đường dẫn) trong ``ALLOWED``.
- Không tự gửi lại lệnh nào. Không biết sàn đã nhận chưa → ``OutcomeUnknownError`` (xem
  ``errors``, ``confirm``).
- Mọi lệnh mang ``recvWindow`` ngắn: sàn từ chối nếu tới nơi muộn hơn (General Info, đọc 2026-12-24:
  nhận khi ``serverTime - timestamp <= recvWindow``). Nhờ vậy "không thấy lệnh" sau hạn đó là chắc.
- Khối lượng và giá nhận ``Decimal``, gửi đúng chữ số đó; làm tròn theo bộ lọc sàn là việc của bên
  gọi.

Đường gửi SL: từ 2025-12-09 sàn chỉ nhận SL qua ``/fapi/v1/algoOrder`` (-4120 nếu gửi đường cũ).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Any, Literal

import httpx
from binance_gateway.client import Revealable
from binance_gateway.clock import ServerClock
from binance_gateway.errors import ForbiddenEndpointError, IpBannedError, RateLimitedError
from binance_gateway.ratelimit import RateGuard
from binance_gateway.signing import signed_query

from binance_orders.errors import (
    ORDER_CODES,
    UNKNOWN_CODES,
    NotSentError,
    OrderRejectedError,
    OutcomeUnknownError,
)
from binance_orders.models import OrderState, StopState, parse_order, parse_stop

log = logging.getLogger("binance_orders")

DEMO_HOST = "demo-fapi.binance.com"
#: Được phép → weight theo IP (thư viện Python chính thức của Binance, đọc 2026-12-24).
ALLOWED: dict[tuple[str, str], int] = {
    ("POST", "/fapi/v1/leverage"): 1,
    ("POST", "/fapi/v1/marginType"): 1,
    ("POST", "/fapi/v1/order"): 0,  # tính vào giới hạn số lệnh, không vào weight
    ("GET", "/fapi/v1/order"): 1,
    ("POST", "/fapi/v1/algoOrder"): 0,
    ("GET", "/fapi/v1/algoOrder"): 1,
    ("DELETE", "/fapi/v1/algoOrder"): 1,
}
RECV_WINDOW_MS = 3000
TIMEOUT = httpx.Timeout(3.0)
CLIENT_ID = re.compile(r"[.A-Z:/a-z0-9_-]{1,36}")  # luật của sàn cho newClientOrderId
_SYMBOL = re.compile(r"[A-Z0-9]{2,20}")
Side = Literal["BUY", "SELL"]
Params = Sequence[tuple[str, str | int]]


def _number(v: Decimal, what: str) -> str:
    """``Decimal`` dương → chữ thường (không ``1E-4``). ``float`` bị từ chối: 0.1 + 0.2 sai số."""
    if not isinstance(v, Decimal) or not v.is_finite() or v <= 0:
        raise ValueError(f"{what} phải là Decimal dương")
    return f"{v:f}"


def _check(symbol: str, side: str | None = None, client_id: str | None = None) -> None:
    if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
        raise ValueError("symbol không hợp lệ")
    if side is not None and side not in ("BUY", "SELL"):
        raise ValueError("side phải là BUY hoặc SELL")
    if client_id is not None:
        _check_id(client_id)


def _check_id(client_id: str) -> None:
    if not isinstance(client_id, str) or not CLIENT_ID.fullmatch(client_id):
        raise ValueError("mã lệnh không hợp lệ")


class DemoOrderClient:
    def __init__(self, api_key: Revealable, api_secret: Revealable, *, guard: RateGuard,
                 server_clock: ServerClock, transport: httpx.BaseTransport | None = None) -> None:
        self._key, self._secret = api_key, api_secret
        self.guard = guard
        self.server_clock = server_clock
        self._http = httpx.Client(timeout=TIMEOUT, transport=transport, follow_redirects=False)

    def close(self) -> None:
        self._http.close()

    # --- lõi ----------------------------------------------------------------------------------

    def _call(self, method: str, path: str, params: Params, *, urgent: bool = True) -> Any:
        """``urgent``: việc bảo vệ vị thế (SL, đóng, hủy, hỏi trạng thái) được dùng cả phần weight
        để dành; lệnh **vào** thì không. Lệnh cấm 418 và thời gian lùi 429 áp cho cả hai."""
        if (method, path) not in ALLOWED:
            raise ForbiddenEndpointError("ENDPOINT_NOT_ALLOWED")
        self.guard.before_request(ALLOWED[method, path], urgent=urgent)
        ts = self.server_clock.timestamp_ms()  # lệch giờ → ClockNotSyncedError, không gửi
        expires = ts + RECV_WINDOW_MS
        query = signed_query(params, timestamp_ms=ts, secret=self._secret.reveal(),
                             recv_window_ms=RECV_WINDOW_MS)
        req = self._http.build_request(method, f"https://{DEMO_HOST}{path}?{query}",
                                       headers={"X-MBX-APIKEY": self._key.reveal()})
        if req.url.scheme != "https" or req.url.host != DEMO_HOST:
            raise ForbiddenEndpointError("NOT_DEMO_HOST")
        try:
            resp = self._http.send(req)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            log.warning("binance demo %s %s: chưa nối được", method, path)
            raise NotSentError("NOT_SENT") from None
        except httpx.HTTPError as e:
            code = "TIMEOUT" if isinstance(e, httpx.TimeoutException) else "NETWORK_ERROR"
            log.warning("binance demo %s %s: không biết kết quả", method, path,
                        extra={"error": code})
            raise OutcomeUnknownError(code, expires_ms=expires) from None
        return self._read(method, path, resp, expires)

    def _read(self, method: str, path: str, resp: httpx.Response, expires: int) -> Any:
        status = resp.status_code
        try:
            data = resp.json()
        except Exception:  # noqa: BLE001 — JSON hỏng, sai bảng mã, lồng quá sâu...
            data = None
        body = data if isinstance(data, dict) else {}
        msg = body.get("msg") if isinstance(body.get("msg"), str) else ""
        self.guard.after_response(status, resp.headers, msg if status == 418 else "")
        log.info("binance demo %s %s %s", method, path, status)
        if status == 418:
            raise IpBannedError("IP_BANNED", http_status=418)
        if status == 429:
            raise RateLimitedError("RATE_LIMITED", http_status=429)
        if status == 200:
            if data is None:
                raise OutcomeUnknownError("BAD_JSON", expires_ms=expires, http_status=200)
            return data
        bcode = body.get("code")
        if isinstance(bcode, bool) or not isinstance(bcode, int):
            bcode = None
        refused = bcode is not None and bcode not in UNKNOWN_CODES and 400 <= status < 500 \
            and status != 408
        # 503 có ba loại (General Info): chỉ "Service Unavailable." và -1008 là chắc chắn thất bại.
        refused = refused or (status == 503 and (bcode == -1008 or msg == "Service Unavailable."))
        if refused:
            name = ORDER_CODES.get(bcode, f"BINANCE_{bcode}") if bcode is not None \
                else "SERVICE_UNAVAILABLE"
            raise OrderRejectedError(name, http_status=status, binance_code=bcode)
        raise OutcomeUnknownError(f"HTTP_{status}", expires_ms=expires, http_status=status,
                                  binance_code=bcode)

    # --- cài đặt cặp --------------------------------------------------------------------------

    def set_isolated(self, symbol: str) -> None:
        """Đặt ký quỹ isolated (DEC-01). Đang isolated sẵn cũng là xong."""
        _check(symbol)
        try:
            self._call("POST", "/fapi/v1/marginType",
                       (("symbol", symbol), ("marginType", "ISOLATED")), urgent=False)
        except OrderRejectedError as e:
            if e.code != "MARGIN_TYPE_UNCHANGED":
                raise

    def set_leverage(self, symbol: str, leverage: int) -> None:
        _check(symbol)
        if isinstance(leverage, bool) or not isinstance(leverage, int) or not 1 <= leverage <= 125:
            raise ValueError("đòn bẩy phải là số nguyên từ 1 tới 125")
        data = self._call("POST", "/fapi/v1/leverage",
                          (("symbol", symbol), ("leverage", leverage)), urgent=False)
        if not isinstance(data, dict) or data.get("symbol") != symbol \
                or data.get("leverage") != leverage:
            raise OrderRejectedError("LEVERAGE_NOT_SET", http_status=200)

    # --- lệnh thị trường ----------------------------------------------------------------------

    def market(self, symbol: str, side: Side, qty: Decimal, client_id: str, *,
               reduce_only: bool) -> OrderState:
        """Lệnh thị trường. ``reduce_only`` bắt buộc ghi rõ: ``True`` = chỉ để đóng, không bao giờ
        mở thêm hay đảo chiều. ``RESULT``: sàn trả luôn kết quả khớp cuối."""
        _check(symbol, side, client_id)
        if not isinstance(reduce_only, bool):
            raise ValueError("reduce_only phải là True hoặc False")
        data = self._call("POST", "/fapi/v1/order", (
            ("symbol", symbol), ("side", side), ("type", "MARKET"),
            ("quantity", _number(qty, "khối lượng")),
            ("reduceOnly", "true" if reduce_only else "false"),
            ("newClientOrderId", client_id), ("newOrderRespType", "RESULT")), urgent=reduce_only)
        return self._own(parse_order(data), symbol, side, client_id)

    def order(self, symbol: str, client_id: str) -> OrderState | None:
        """Hỏi một lệnh theo mã. ``None`` = sàn nói **không có** (-2013)."""
        _check(symbol, client_id=client_id)
        try:
            data = self._call("GET", "/fapi/v1/order",
                              (("symbol", symbol), ("origClientOrderId", client_id)))
        except OrderRejectedError as e:
            if e.code == "NO_SUCH_ORDER":
                return None
            raise
        return self._own(parse_order(data), symbol, None, client_id)

    def order_by_id(self, symbol: str, order_id: int) -> OrderState | None:
        """Hỏi một lệnh theo số của sàn, để biết **ai** đã đóng vị thế: sàn thanh lý thì mã lệnh bắt
        đầu bằng ``autoclose-``. ``None`` = sàn nói không có."""
        _check(symbol)
        if isinstance(order_id, bool) or not isinstance(order_id, int) or order_id <= 0:
            raise ValueError("số lệnh không hợp lệ")
        try:
            data = self._call("GET", "/fapi/v1/order",
                              (("symbol", symbol), ("orderId", order_id)))
        except OrderRejectedError as e:
            if e.code == "NO_SUCH_ORDER":
                return None
            raise
        got = parse_order(data)
        if got is None or got.order_id != order_id or got.symbol != symbol:
            raise OutcomeUnknownError("ECHO_MISMATCH", http_status=200, expires_ms=None)
        return got

    # --- SL trên sàn --------------------------------------------------------------------------

    def stop(self, symbol: str, side: Side, trigger: Decimal, client_id: str, *,
             qty: Decimal | None = None) -> StopState:
        """SL ``STOP_MARKET`` theo **giá đánh dấu**, không bảo vệ giá (DEC-82). ``qty`` trống: chạm
        thì đóng hết vị thế; có ``qty``: chỉ-giảm đúng khối lượng đó."""
        _check(symbol, side, client_id)
        size: Params = (("closePosition", "true"),) if qty is None else (
            ("quantity", _number(qty, "khối lượng")), ("reduceOnly", "true"))
        data = self._call("POST", "/fapi/v1/algoOrder", (
            ("algoType", "CONDITIONAL"), ("symbol", symbol), ("side", side),
            ("type", "STOP_MARKET"), ("triggerPrice", _number(trigger, "giá SL")),
            ("workingType", "MARK_PRICE"), ("priceProtect", "false"), *size,
            ("clientAlgoId", client_id)))
        got = self._own(parse_stop(data), symbol, side, client_id)
        if got.trigger != trigger:
            raise OutcomeUnknownError("ECHO_MISMATCH", http_status=200, expires_ms=None)
        return got

    def stop_state(self, client_id: str) -> StopState | None:
        """Hỏi một SL theo mã. ``None`` = sàn nói **không có**."""
        _check_id(client_id)
        try:
            data = self._call("GET", "/fapi/v1/algoOrder", (("clientAlgoId", client_id),))
        except OrderRejectedError as e:
            if e.code == "NO_SUCH_ORDER":
                return None
            raise
        return self._own(parse_stop(data), None, None, client_id)

    def cancel_stop(self, client_id: str) -> bool:
        """Hủy một SL. ``False`` = sàn nói không còn lệnh đó để hủy (đã chạm, đã hủy, chưa từng
        có): bên gọi phải hỏi ``stop_state`` để biết là trường hợp nào."""
        _check_id(client_id)
        try:
            data = self._call("DELETE", "/fapi/v1/algoOrder", (("clientAlgoId", client_id),))
        except OrderRejectedError as e:
            if e.code in ("CANCEL_REJECTED", "NO_SUCH_ORDER"):
                return False
            raise
        if not isinstance(data, dict) or data.get("clientAlgoId") != client_id:
            raise OutcomeUnknownError("ECHO_MISMATCH", http_status=200, expires_ms=None)
        return True

    @staticmethod
    def _own[T: (OrderState, StopState)](got: T | None, symbol: str | None, side: str | None,
                                         client_id: str) -> T:
        """Sàn trả 200 nhưng không đọc được, hoặc là lệnh khác → coi như chưa biết, phải hỏi lại."""
        if got is None or got.client_id != client_id or (symbol and got.symbol != symbol) \
                or (side and got.side != side):
            raise OutcomeUnknownError("ECHO_MISMATCH", http_status=200, expires_ms=None)
        return got
