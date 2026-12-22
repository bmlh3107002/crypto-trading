"""Enum dùng chung (CORE-03). Không dùng chuỗi tự do cho trạng thái an toàn.

Nguồn: gold_trading@72b7dd2 ``backend/src/gold_trading/common/enums.py`` (chỉ các enum GĐ0 cần;
enum khác — Side, Bias, Regime, RiskOutcome, OrderState... — thêm ở giai đoạn dùng tới).
Thêm mới: ``BinanceEnv`` (DEC-08).

Giá trị = tên, chữ hoa, không khoảng trắng. Pydantic chỉ nhận đúng giá trị
(không nhận ``"live"`` hay ``" LIVE"``) → không có đường "gần đúng" dẫn tới trạng thái nguy hiểm.
"""

from __future__ import annotations

from enum import StrEnum, unique


@unique
class SourceStatus(StrEnum):
    """Trạng thái một nguồn dữ liệu tại thời điểm đánh giá."""

    HEALTHY = "HEALTHY"
    STALE = "STALE"
    MISSING = "MISSING"
    INVALID = "INVALID"


@unique
class SafetyState(StrEnum):
    """Máy trạng thái Safety (đặc tả 08). Chỉ ``ACTIVE`` cho phép lệnh mới."""

    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    HALTED = "HALTED"


@unique
class TradingMode(StrEnum):
    """Chế độ chạy. ``LIVE`` khóa mặc định; ``SHADOW`` / ``LIVE`` bị chặn khi dữ liệu là SAMPLE."""

    BACKTEST = "BACKTEST"
    PAPER = "PAPER"
    SHADOW = "SHADOW"
    LIVE = "LIVE"


@unique
class BinanceEnv(StrEnum):
    """Môi trường Binance (DEC-08). Base URL cố định theo giá trị này, không cho nhập URL tùy ý.

    ``MAINNET`` là tiền thật; LIVE chỉ có thể bật khi môi trường là ``MAINNET`` và kiểm khóa đạt.
    """

    TESTNET = "TESTNET"
    MAINNET = "MAINNET"


#: Chế độ có thể dẫn tới lệnh thật hoặc ảnh hưởng quyết định thật → bị chặn khi dữ liệu SAMPLE.
MODES_BLOCKED_ON_SAMPLE: frozenset[TradingMode] = frozenset({TradingMode.SHADOW, TradingMode.LIVE})


@unique
class AuditOutcome(StrEnum):
    """Kết quả một hành động ghi audit."""

    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    NOOP = "NOOP"


@unique
class LoginOutcome(StrEnum):
    """Kết quả một lần đăng nhập Dashboard (SEC-01)."""

    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    LOCKED_OUT = "LOCKED_OUT"


@unique
class Timeframe(StrEnum):
    """Khung nến (DEC-14): H1 là khung chính, H4 / D1 làm bối cảnh. Giá trị = ``interval`` của
    Binance; cả ba căn theo UTC."""

    H1 = "1h"
    H4 = "4h"
    D1 = "1d"
