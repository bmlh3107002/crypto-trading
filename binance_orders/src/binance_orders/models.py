"""Trạng thái lệnh đọc từ phản hồi của sàn. Thiếu trường, số lạ → ``None``, không đoán.

Dạng phản hồi: thư viện Python chính thức của Binance (``test_trade_api.py``, đọc 2026-12-24)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

#: Lệnh thường đã xong hẳn, không khớp thêm được nữa.
ORDER_DONE = frozenset({"FILLED", "CANCELED", "EXPIRED", "EXPIRED_IN_MATCH", "REJECTED"})
STOP_GONE = frozenset({"CANCELED", "EXPIRED", "REJECTED"})


@dataclass(frozen=True)
class OrderState:
    order_id: int
    client_id: str
    symbol: str
    side: str
    status: str
    qty: Decimal
    filled: Decimal
    #: ``None`` = sàn không ghi giá khớp trung bình (chưa khớp gì, hoặc phản hồi thiếu).
    avg_price: Decimal | None
    reduce_only: bool
    updated_ms: int

    @property
    def done(self) -> bool:
        return self.status in ORDER_DONE


@dataclass(frozen=True)
class StopState:
    algo_id: int
    client_id: str
    symbol: str
    side: str
    kind: str
    status: str
    trigger: Decimal
    close_position: bool
    reduce_only: bool
    #: Khối lượng; 0 khi ``close_position``.
    qty: Decimal
    working_type: str
    price_protect: bool
    created_ms: int
    updated_ms: int
    #: Lệnh thật sinh ra khi SL chạm; ``None`` = chưa chạm, hoặc sàn chưa ghi.
    fired_order: int | None = None

    @property
    def waiting(self) -> bool:
        """Đang nằm chờ trên sàn. Mọi trạng thái khác (kể cả lạ) không được coi là có SL."""
        return self.status == "NEW"

    @property
    def gone(self) -> bool:
        """Đã mất mà **không** đóng gì (Algo Status, đọc 2026-12-24). Không ``waiting`` cũng không
        ``gone`` (``TRIGGERING``, ``TRIGGERED``, ``FINISHED``, chữ lạ) = đang hoặc đã chạm."""
        return self.status in STOP_GONE and self.fired_order is None


class _BadError(ValueError):
    pass


def _text(d: dict[str, Any], k: str) -> str:
    v = d.get(k)
    if not isinstance(v, str) or not v:
        raise _BadError
    return v


def _int(d: dict[str, Any], k: str) -> int:
    v = d.get(k)
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        raise _BadError
    return v


def _flag(d: dict[str, Any], k: str) -> bool:
    v = d.get(k)
    if not isinstance(v, bool):
        raise _BadError
    return v


def _dec(v: object) -> Decimal:
    if not isinstance(v, str):
        raise _BadError
    try:
        n = Decimal(v)
    except InvalidOperation:
        raise _BadError from None
    if not n.is_finite() or n < 0:
        raise _BadError
    return n


def parse_order(d: Any) -> OrderState | None:
    if not isinstance(d, dict):
        return None
    try:
        filled = _dec(d.get("executedQty"))
        avg = _dec(d["avgPrice"]) if "avgPrice" in d else Decimal(0)
        return OrderState(
            order_id=_int(d, "orderId"), client_id=_text(d, "clientOrderId"),
            symbol=_text(d, "symbol"), side=_text(d, "side"), status=_text(d, "status"),
            qty=_dec(d.get("origQty")), filled=filled,
            avg_price=avg if avg > 0 and filled > 0 else None,
            reduce_only=_flag(d, "reduceOnly"), updated_ms=_int(d, "updateTime"))
    except _BadError:
        return None


def parse_stop(d: Any) -> StopState | None:
    if not isinstance(d, dict):
        return None
    try:
        whole = _flag(d, "closePosition")
        qty = d.get("quantity")
        fired = d.get("actualOrderId") or None  # chưa chạm: sàn trả ""
        if fired is not None and not (isinstance(fired, str) and fired.isascii()
                                      and fired.isdigit()):
            raise _BadError
        return StopState(
            algo_id=_int(d, "algoId"), client_id=_text(d, "clientAlgoId"),
            symbol=_text(d, "symbol"), side=_text(d, "side"), kind=_text(d, "orderType"),
            status=_text(d, "algoStatus"), trigger=_dec(d.get("triggerPrice")),
            close_position=whole, reduce_only=_flag(d, "reduceOnly"),
            # Lệnh đóng hết: tài liệu không nói ``quantity`` là "0", trống hay thiếu.
            qty=Decimal(0) if whole and not qty else _dec(qty),
            working_type=_text(d, "workingType"), price_protect=_flag(d, "priceProtect"),
            created_ms=_int(d, "createTime"), updated_ms=_int(d, "updateTime"),
            fired_order=int(fired) if fired else None)
    except _BadError:
        return None
