"""Tài khoản người dùng trên sàn, đúng như sàn trả (MAN-03). Chỉ để xem, không lưu DB."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum, unique
from typing import Annotated

from pydantic import Field

from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract

Positive = Annotated[Decimal, Field(gt=0)]


@unique
class ExitKind(StrEnum):
    """Lệnh chờ ở chiều đóng vị thế."""
    STOP = "STOP"
    TAKE_PROFIT = "TAKE_PROFIT"
    TRAILING = "TRAILING"
    LIMIT = "LIMIT"  # lệnh giới hạn thường
    OTHER = "OTHER"  # loại bot chưa biết


@unique
class ExitNote(StrEnum):
    # Không tính là SL:
    AFTER_LIQUIDATION = "AFTER_LIQUIDATION"  # giá thanh lý tới trước
    NOT_ACTIVE = "NOT_ACTIVE"  # trạng thái khác NEW
    # Vẫn tính, nhưng có điểm yếu:
    MAY_NOT_FILL = "MAY_NOT_FILL"  # SL bằng lệnh giới hạn
    CAN_OPEN_NEW = "CAN_OPEN_NEW"  # không phải lệnh chỉ-giảm
    PRICE_PROTECT = "PRICE_PROTECT"  # sàn có thể không kích hoạt lúc giá giật


@unique
class Protection(StrEnum):
    """SL trên sàn che được bao nhiêu khối lượng của vị thế."""
    FULL = "FULL"
    PARTIAL = "PARTIAL"
    NONE = "NONE"


class ExitOrder(Contract):
    kind: ExitKind
    #: Giá kích hoạt; ``None`` = không có, hoặc sàn không cho biết (trailing).
    trigger: Positive | None = None
    #: Giá đặt của lệnh giới hạn.
    limit: Positive | None = None
    #: ``None`` = đóng hết vị thế (``closePosition``) hoặc loại bot chưa biết.
    qty: Positive | None = None
    closes_all: bool = False
    #: Được tính là SL đang bảo vệ vị thế.
    counted: bool = False
    notes: tuple[ExitNote, ...] = ()


class AccountPosition(Contract):
    symbol: str
    side: Side
    qty: Positive
    entry: Positive
    mark: Positive
    #: Giá thanh lý của sàn; ``None`` = sàn trả 0 (không có).
    liquidation: Positive | None
    leverage: Annotated[int, Field(ge=1)]
    isolated: bool
    #: Ký quỹ riêng của vị thế, chưa cộng lãi lỗ đang treo; ``None`` khi dùng cross.
    margin: Positive | None
    margin_asset: str
    notional: Annotated[Decimal, Field(ge=0)]
    unrealized: Decimal
    protection: Protection
    #: Khối lượng được SL che, không quá ``qty``.
    covered: Annotated[Decimal, Field(ge=0)]
    exits: tuple[ExitOrder, ...] = ()
    #: Số lệnh chờ khác của cặp này (vào lệnh, nhồi thêm, hoặc của chiều kia).
    other_orders: Annotated[int, Field(ge=0)] = 0


class AssetBalance(Contract):
    asset: str
    wallet: Decimal


class AccountSnapshot(Contract):
    env: BinanceEnv
    #: Lúc **bắt đầu** đọc: số liệu không thể mới hơn mốc này.
    read_at: UtcDatetime
    #: USDT ở ví Futures.
    wallet: Decimal
    available: Decimal
    unrealized: Decimal
    other_assets: tuple[AssetBalance, ...] = ()
    #: Chế độ hai chiều; nhiều loại tài sản ký quỹ.
    hedge_mode: bool
    multi_assets: bool
    positions: tuple[AccountPosition, ...] = ()

    @property
    def empty(self) -> bool:
        """Không có gì cả: có thể tài khoản trống thật, cũng có thể khóa thiếu quyền."""
        return not self.positions and self.wallet == 0 and not self.other_assets
