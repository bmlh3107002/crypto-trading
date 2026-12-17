"""Kiểm quyền khóa API khi backend chạy (SEC-04 nối vào khởi động — OPS-01).

Case 0-C12..0-C14, 0-C20.

- Chạy ở luồng nền ngay khi backend lên (không chặn khởi động; trong lúc chờ Dashboard hiện
  ``RUNNING``). GĐ0 chưa có lệnh, và sau khởi động Safety không bao giờ ở ACTIVE (DB-03), nên chạy
  nền không mở cửa cho lệnh nào.
- ``FAILED`` → HALT (``enforce``). ``UNKNOWN`` → thử lại có backoff: 60 s nhân đôi, trần 15 phút
  (0-C14). ``OK`` / ``NOT_APPLICABLE`` / ``FAILED`` → dừng (kết quả không đổi nếu không đổi khóa;
  đổi khóa cần khởi động lại).
- Binance trả **418** ở bất kỳ request nào của các client tạo ở đây → ``on_ban`` → HALT
  ``IP_BANNED`` ngay (0-C20).
- Lỗi bất ngờ (lập trình, DB) → ``UNKNOWN`` ``CHECK_ERROR``: không bao giờ coi là đạt; log chỉ ghi
  loại lỗi, không ghi nội dung (có thể chứa URL ký).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Literal

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.security.api_key_check import KeyCheckResult, KeyCheckStatus, enforce

if TYPE_CHECKING:
    from binance_gateway.ratelimit import RateGuard

log = logging.getLogger("crypto_trading.key_check")

BASE_RETRY = timedelta(seconds=60)
MAX_RETRY = timedelta(minutes=15)

KeyCheckView = Literal["NOT_RUN", "RUNNING", "OK", "FAILED", "UNKNOWN", "NOT_APPLICABLE"]


@dataclass(frozen=True)
class KeyCheckSnapshot:
    status: KeyCheckView
    reasons: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def retry_delay(attempt: int) -> timedelta:
    """Độ trễ trước lần thử thứ ``attempt + 1`` (``attempt`` ≥ 1)."""
    if attempt < 1:
        raise ValueError("attempt phải ≥ 1")
    return min(BASE_RETRY * (2 ** min(attempt - 1, 16)), MAX_RETRY)


class KeyCheckMonitor:
    def __init__(self, run: Callable[[], KeyCheckResult], safety: SafetySupervisor, *,
                 clock: Clock = utcnow) -> None:
        self._run = run
        self._safety = safety
        self._clock = clock
        self._lock = threading.Lock()
        self._snapshot = KeyCheckSnapshot("NOT_RUN")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.attempts = 0

    @property
    def snapshot(self) -> KeyCheckSnapshot:
        with self._lock:
            return self._snapshot

    def _set(self, snap: KeyCheckSnapshot) -> None:
        with self._lock:
            self._snapshot = snap

    def check_once(self) -> KeyCheckResult:
        self.attempts += 1
        if self.snapshot.status == "NOT_RUN":
            self._set(KeyCheckSnapshot("RUNNING"))
        try:
            result = self._run()
        except Exception as e:  # noqa: BLE001 — không bao giờ coi lỗi là đạt
            log.error("kiểm khóa lỗi bất ngờ", extra={"error_type": type(e).__name__})
            result = KeyCheckResult(KeyCheckStatus.UNKNOWN, ("CHECK_ERROR",))
        try:
            halted = enforce(result, self._safety)
        except Exception as e:  # noqa: BLE001
            # Không HALT được (DB lỗi): Safety đọc DB lỗi → allows_new_orders() = False (0-C32).
            log.critical("kiểm khóa FAILED nhưng không ghi được HALT",
                         extra={"error_type": type(e).__name__})
            halted = False
        self._set(KeyCheckSnapshot(result.status.value, result.reasons, result.warnings))
        level = logging.INFO if result.status in (KeyCheckStatus.OK,
                                                  KeyCheckStatus.NOT_APPLICABLE) else logging.ERROR
        log.log(level, "kiểm quyền khóa", extra={"status": result.status.value,
                                                  "reasons": list(result.reasons),
                                                  "warnings": list(result.warnings),
                                                  "halted": halted})
        return result

    def run_until_settled(self, wait: Callable[[float], bool] | None = None) -> None:
        """Chạy tới khi kết quả khác ``UNKNOWN`` hoặc bị dừng. ``wait(giây)`` trả True nếu dừng."""
        wait = wait or self._stop.wait
        while True:
            result = self.check_once()
            if result.status is not KeyCheckStatus.UNKNOWN:
                return
            if wait(retry_delay(self.attempts).total_seconds()):
                return

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self.run_until_settled, name="ct-key-check",
                                        daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)


def binance_guard(safety: SafetySupervisor, clock: Clock = utcnow) -> RateGuard:
    """``RateGuard`` có ``on_ban`` → HALT ``IP_BANNED`` (0-C20). Backend tạo **một** guard cho mỗi
    host Binance và dùng chung cho mọi client tới host đó (kiểm khóa, đồng hồ...): sau 418 không
    client nào gửi thêm request tới host đó nữa."""
    from binance_gateway.ratelimit import RateGuard

    def on_ban() -> None:
        log.critical("Binance trả 418 — IP bị cấm, HALT")
        safety.halt("IP_BANNED", trigger_source="binance-gateway", actor="system")

    return RateGuard(clock, on_ban=on_ban)


def binance_key_check(env: Mapping[str, str], benv: BinanceEnv, safety: SafetySupervisor, *,
                      transport: object | None = None, clock: Clock = utcnow,
                      fapi_guard: RateGuard | None = None,
                      sapi_guard: RateGuard | None = None) -> Callable[[], KeyCheckResult]:
    """Hàm kiểm thật: đo giờ server (cần để ký) rồi gọi ``apiRestrictions``. 418 → HALT ngay."""
    from binance_gateway.client import BinanceReadClient
    from binance_gateway.clock import ServerClock
    from binance_gateway.errors import GatewayError, IpBannedError

    from crypto_trading.config.binance import ConfigError, endpoints_for, load_credentials
    from crypto_trading.security.api_key_check import check_api_key

    fapi_guard = fapi_guard or binance_guard(safety, clock)
    sapi_guard = sapi_guard or binance_guard(safety, clock)

    def run() -> KeyCheckResult:
        if benv is BinanceEnv.TESTNET:
            return check_api_key(benv, None, None)
        try:
            creds = load_credentials(env)
        except ConfigError:
            return KeyCheckResult(KeyCheckStatus.UNKNOWN, ("BAD_CREDENTIALS",))
        ep = endpoints_for(benv)
        sc = ServerClock(clock)
        kw = {"server_clock": sc, "clock": clock, "transport": transport}
        fapi = BinanceReadClient(ep.futures_rest, guard=fapi_guard, **kw)
        sapi = BinanceReadClient(ep.sapi_rest or "", guard=sapi_guard, **kw)
        try:
            try:
                fapi.sync_time()
            except IpBannedError:
                return KeyCheckResult(KeyCheckStatus.FAILED, ("IP_BANNED",))
            except GatewayError as e:
                return KeyCheckResult(KeyCheckStatus.UNKNOWN, (f"TIME_{e.code}",))
            return check_api_key(benv, sapi, creds)
        finally:
            fapi.close()
            sapi.close()

    return run
