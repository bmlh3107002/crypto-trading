"""Kiểm quyền khóa API Binance (SEC-04, DEC-09; case 0-C12..0-C16, 0-C20).

Dựa trên ``GET /sapi/v1/account/apiRestrictions`` (tài liệu Wallet → Account → Get API Key
Permission, đọc 2026-12-15). Trường dùng: ``enableWithdrawals``, ``ipRestrict``, ``enableFutures``,
``enableInternalTransfer``, ``permitsUniversalTransfer`` (+ các quyền khác chỉ để cảnh báo).

Quy tắc (MAINNET):
- **Đạt** khi và chỉ khi: ``enableWithdrawals is False``, ``ipRestrict is True``,
  ``enableFutures is True``, ``enableInternalTransfer is False``,
  ``permitsUniversalTransfer is False`` — đúng kiểu ``bool``; thiếu trường / sai kiểu → không đạt.
  Hai quyền chuyển tiền nội bộ bot không cần → tắt theo nguyên tắc quyền tối thiểu (DEC-11).
- Quyền khác bot không cần (spot/margin, margin, options, portfolio margin) đang bật → **cảnh báo**,
  không chặn.
- Không đọc được (mạng, timeout, -2015, đồng hồ chưa đồng bộ, JSON lạ) → ``UNKNOWN``: không đạt,
  **không** HALT (lỗi tạm thời); 418 → HALT (0-C20).
- Quyền nguy hiểm rõ ràng (rút tiền, không giới hạn IP, chuyển nội bộ) → ``FAILED`` + HALT.

TESTNET: không có ``/sapi`` → ``NOT_APPLICABLE`` (không đạt cho LIVE — LIVE vốn đã cần MAINNET).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum, unique
from typing import Any

from binance_gateway.client import BinanceReadClient
from binance_gateway.errors import GatewayError, IpBannedError

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.safety.supervisor import SafetySupervisor


@unique
class KeyCheckStatus(StrEnum):
    OK = "OK"
    FAILED = "FAILED"  # quyền nguy hiểm → HALT
    UNKNOWN = "UNKNOWN"  # không đọc được → không đạt, không HALT
    NOT_APPLICABLE = "NOT_APPLICABLE"  # TESTNET


#: Trường bắt buộc → giá trị bắt buộc (đúng kiểu bool).
REQUIRED: Mapping[str, bool] = {
    "enableWithdrawals": False,
    "ipRestrict": True,
    "enableFutures": True,
    "enableInternalTransfer": False,
    "permitsUniversalTransfer": False,
}
#: Sai ở các trường này là **nguy hiểm** (tiền có thể rời tài khoản / khóa dùng được từ mọi IP).
DANGEROUS = frozenset({"enableWithdrawals", "ipRestrict", "enableInternalTransfer",
                       "permitsUniversalTransfer"})
#: Quyền bot không cần — bật thì cảnh báo.
UNNEEDED = ("enableSpotAndMarginTrading", "enableMargin", "enableVanillaOptions",
            "enablePortfolioMarginTrading")


@dataclass(frozen=True)
class KeyCheckResult:
    status: KeyCheckStatus
    reasons: tuple[str, ...] = ()
    warnings: tuple[str, ...] = field(default=())

    @property
    def ok(self) -> bool:
        return self.status is KeyCheckStatus.OK


def evaluate_restrictions(data: Any) -> KeyCheckResult:
    """Đánh giá phản hồi ``apiRestrictions`` (thuần, không gọi mạng)."""
    if not isinstance(data, Mapping):
        return KeyCheckResult(KeyCheckStatus.UNKNOWN, ("BAD_RESPONSE",))
    reasons: list[str] = []
    dangerous = False
    for name, want in REQUIRED.items():
        got = data.get(name)
        if not isinstance(got, bool):
            reasons.append(f"{name.upper()}_MISSING")
        elif got is not want:
            reasons.append(f"{name.upper()}_{'ON' if got else 'OFF'}")
            dangerous |= name in DANGEROUS
    warnings = tuple(f"{n.upper()}_ON" for n in UNNEEDED if data.get(n) is True)
    if dangerous:
        return KeyCheckResult(KeyCheckStatus.FAILED, tuple(reasons), warnings)
    if reasons:
        # Thiếu trường hoặc thiếu quyền Futures: không đạt; thiếu trường là không đọc được.
        status = (KeyCheckStatus.UNKNOWN if all(r.endswith("_MISSING") for r in reasons)
                  else KeyCheckStatus.FAILED)
        return KeyCheckResult(status, tuple(reasons), warnings)
    return KeyCheckResult(KeyCheckStatus.OK, (), warnings)


def evaluate_view_key(data: Any) -> KeyCheckResult:
    """Khóa riêng chỉ để xem (MAN-03, DEC-74): đòi quyền đọc, cấm rút tiền, cấm chuyển nội bộ, phải
    giới hạn IP. **Không** đòi quyền Futures; bật thì cảnh báo, vì khóa đó đặt được lệnh."""
    if not isinstance(data, Mapping):
        return KeyCheckResult(KeyCheckStatus.UNKNOWN, ("BAD_RESPONSE",))
    want = {"enableReading": True} | {n: v for n, v in REQUIRED.items() if n in DANGEROUS}
    wrong = tuple(f"{n.upper()}_{'ON' if data[n] else 'OFF'}" for n, v in want.items()
                  if isinstance(data.get(n), bool) and data[n] is not v)
    missing = tuple(f"{n.upper()}_MISSING" for n in want if not isinstance(data.get(n), bool))
    warnings = tuple(f"{n.upper()}_ON" for n in ("enableFutures", *UNNEEDED)
                     if data.get(n) is True)
    status = (KeyCheckStatus.FAILED if wrong else KeyCheckStatus.UNKNOWN if missing
              else KeyCheckStatus.OK)
    return KeyCheckResult(status, wrong + missing, warnings)


def check_api_key(
    env: BinanceEnv,
    sapi_client: BinanceReadClient | None,
    credentials: BinanceCredentials | None,
) -> KeyCheckResult:
    """Gọi sàn và đánh giá. Không bao giờ ném lỗi ra ngoài — trừ khi lập trình sai."""
    if env is BinanceEnv.TESTNET:
        return KeyCheckResult(KeyCheckStatus.NOT_APPLICABLE, ("TESTNET_HAS_NO_SAPI",))
    if sapi_client is None:
        return KeyCheckResult(KeyCheckStatus.UNKNOWN, ("NO_SAPI_CLIENT",))
    if credentials is None:
        return KeyCheckResult(KeyCheckStatus.UNKNOWN, ("NO_CREDENTIALS",))
    try:
        data = sapi_client.api_restrictions(credentials.api_key, credentials.api_secret)
    except IpBannedError:
        return KeyCheckResult(KeyCheckStatus.FAILED, ("IP_BANNED",))
    except GatewayError as e:
        return KeyCheckResult(KeyCheckStatus.UNKNOWN, (e.code,))
    return evaluate_restrictions(data)


def enforce(result: KeyCheckResult, safety: SafetySupervisor) -> bool:
    """Kết quả ``FAILED`` → HALT Safety. Trả ``True`` nếu đã HALT (hoặc đã ở HALTED)."""
    if result.status is not KeyCheckStatus.FAILED:
        return False
    reason = "IP_BANNED" if "IP_BANNED" in result.reasons else "API_KEY_UNSAFE"
    safety.halt(reason, trigger_source="api-key-check", actor="system")
    return True
