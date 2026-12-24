"""Một lệnh do bot tự đặt và từng việc đã xảy ra với nó (EXE-03). Thiết kế:
``docs/thiet-ke/29-giu-lenh-an-toan.md``."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum, unique
from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from crypto_trading.common.enums import Side
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Price, Symbol
from crypto_trading.contracts.records import ReasonCode
from crypto_trading.contracts.risk_ledger import TradeId


class OrderPlan(Contract):
    """Đủ mọi số để vào và giữ một lệnh. Không đổi được sau khi đã ghi."""
    trade_id: TradeId
    #: Nguồn tín hiệu, vd. ``drill-1``.
    source: Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,32}$")]
    symbol: Symbol
    side: Side
    qty: Price
    stop: Price
    leverage: Annotated[int, Field(ge=1, le=125)]
    #: Giá xấu nhất còn được vào (mua: cao nhất, bán: thấp nhất).
    worst_price: Price
    #: Tới giờ này mà chưa gửi thì bỏ.
    valid_until: UtcDatetime
    #: Tới giờ này thì tự đóng. ``None``: chỉ ra khi chạm SL (``breakout-1``).
    exit_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def _check(self) -> OrderPlan:
        if self.side.sign * (self.worst_price - self.stop) <= 0:
            raise ValueError("SL phải nằm phía lỗ của giá vào")
        return self


@unique
class Step(StrEnum):
    """Việc đã xảy ra. Mã SL và mã lệnh đóng trên sàn suy ra từ ``trade_id`` và ``n``."""
    SEND = "SEND"  # sắp gửi lệnh vào; ghi xong mới gửi, mỗi lệnh đúng một lần
    NOT_FILLED = "NOT_FILLED"  # chắc chắn không khớp gì: xong
    FILLED = "FILLED"
    STOP_SEND = "STOP_SEND"
    STOP_LIVE = "STOP_LIVE"  # đọc lại thấy SL đang chờ trên sàn
    STOP_GONE = "STOP_GONE"  # SL mất mà không đóng gì, hoặc bị bot thay bằng SL mới
    STOP_MOVE = "STOP_MOVE"  # đã quyết dời SL tới ``price``; SL cũ còn tới khi thấy SL mới
    MUST_CLOSE = "MUST_CLOSE"  # đã quyết đóng, không quay lại
    CLOSE_SEND = "CLOSE_SEND"
    INCIDENT = "INCIDENT"  # chuyện lạ, bot đã tự tạm dừng
    CLOSED = "CLOSED"  # sàn xác nhận hết khối lượng: xong


ENDS = frozenset({Step.NOT_FILLED, Step.CLOSED})
_NEEDS: dict[Step, frozenset[str]] = {
    Step.SEND: frozenset({"plan"}),
    Step.NOT_FILLED: frozenset({"reason"}),
    Step.FILLED: frozenset({"order_id", "qty", "at_ms"}),
    Step.STOP_SEND: frozenset({"n", "price"}),
    Step.STOP_LIVE: frozenset({"n"}),
    Step.STOP_GONE: frozenset({"n", "reason"}),
    Step.STOP_MOVE: frozenset({"price"}),
    Step.MUST_CLOSE: frozenset({"reason"}),
    Step.CLOSE_SEND: frozenset({"n", "qty"}),
    Step.INCIDENT: frozenset({"reason"}),
    Step.CLOSED: frozenset({"reason"}),
}
#: Được có, không bắt buộc.
_MAY: dict[Step, frozenset[str]] = {
    Step.STOP_SEND: frozenset({"qty"}),
    Step.CLOSED: frozenset({"entry", "price", "qty", "realized", "fee", "funding"}),
}


class TradeEvent(Contract):
    event_id: Annotated[str, StringConstraints(pattern=r"^tr_[0-9a-f]{32}$")]
    trade_id: TradeId
    step: Step
    at: UtcDatetime
    plan: OrderPlan | None = None
    #: Lần thứ mấy của SL hoặc của lệnh đóng.
    n: Annotated[int, Field(ge=1)] | None = None
    order_id: Annotated[int, Field(gt=0)] | None = None
    #: ``STOP_SEND`` không có ``qty``: SL đóng hết vị thế.
    qty: Price | None = None
    #: ``STOP_SEND``, ``STOP_MOVE``: giá kích hoạt. ``CLOSED``: giá đóng trung bình.
    price: Price | None = None
    #: Giờ khớp theo sàn.
    at_ms: Annotated[int, Field(gt=0)] | None = None
    reason: ReasonCode | None = None
    #: ``CLOSED``: giá vào trung bình và lãi lỗ sàn ghi, **chưa** trừ phí và funding. Trống khi sàn
    #: không có lần khớp nào giải thích vị thế đã mất.
    entry: Price | None = None
    realized: Decimal | None = None
    #: ``CLOSED``: phí hai đầu (số dương) và funding (âm là đã trả), theo sàn. Trống = sàn không cho
    #: biết, không phải là 0.
    fee: Decimal | None = None
    funding: Decimal | None = None

    @model_validator(mode="after")
    def _check(self) -> TradeEvent:
        have = {k for k in type(self).model_fields
                if k not in ("event_id", "trade_id", "step", "at") and getattr(self, k) is not None}
        need = _NEEDS[self.step]
        if not need <= have <= need | _MAY.get(self.step, frozenset()):
            raise ValueError(f"{self.step}: thiếu hoặc thừa trường")
        if self.plan is not None and self.plan.trade_id != self.trade_id:
            raise ValueError("kế hoạch của lệnh khác")
        return self
