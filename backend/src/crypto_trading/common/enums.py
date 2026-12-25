"""Enum dùng chung (CORE-03). Không dùng chuỗi tự do cho trạng thái an toàn.

Nguồn: gold_trading@72b7dd2 ``backend/src/gold_trading/common/enums.py`` (chỉ các enum GĐ0 cần;
enum khác — Bias, Regime, RiskOutcome, OrderState... — thêm ở giai đoạn dùng tới).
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


@unique
class Side(StrEnum):
    """Chiều vị thế. Chế độ một chiều (DEC-37): mỗi cặp chỉ có một trong hai."""

    LONG = "LONG"
    SHORT = "SHORT"

    @property
    def sign(self) -> int:
        return 1 if self is Side.LONG else -1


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


@unique
class Metric(StrEnum):
    """Số đo vị thế / dòng tiền (ING-08, ING-09). Tỷ lệ long là phần trong tổng (0–1)."""

    FUNDING_RATE = "FUNDING_RATE"
    FUNDING_MARK_PRICE = "FUNDING_MARK_PRICE"
    OPEN_INTEREST = "OPEN_INTEREST"  # theo coin
    OPEN_INTEREST_VALUE = "OPEN_INTEREST_VALUE"  # theo USDT
    GLOBAL_LONG_ACCOUNT = "GLOBAL_LONG_ACCOUNT"  # mọi tài khoản, đếm tài khoản
    TOP_LONG_ACCOUNT = "TOP_LONG_ACCOUNT"  # tài khoản lớn, đếm tài khoản
    TOP_LONG_POSITION = "TOP_LONG_POSITION"  # tài khoản lớn, theo khối lượng vị thế


@unique
class OfficialSource(StrEnum):
    """Nguồn chính thức ngoài dữ liệu giá (ING-10, ING-11)."""

    FED_CALENDAR = "FED_CALENDAR"
    BEA_CALENDAR = "BEA_CALENDAR"
    BLS_CALENDAR = "BLS_CALENDAR"
    FED_NEWS = "FED_NEWS"
    BINANCE_STATUS = "BINANCE_STATUS"
    BINANCE_NEWS = "BINANCE_NEWS"


@unique
class EconomicEvent(StrEnum):
    """Lần công bố kinh tế Mỹ có thể làm giá biến động mạnh (ING-10)."""

    FOMC_STATEMENT = "FOMC_STATEMENT"
    FOMC_PRESS_CONFERENCE = "FOMC_PRESS_CONFERENCE"
    FOMC_MINUTES = "FOMC_MINUTES"
    CPI = "CPI"
    NFP = "NFP"
    PCE = "PCE"
    GDP = "GDP"
