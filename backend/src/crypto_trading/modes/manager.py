"""Mode Manager (MOD-01, MOD-02, đặc tả 12). LIVE khóa mặc định.

Nguồn: gold_trading@72b7dd2 ``modes/manager.py``. Khác bot vàng:

- DB là nguồn sự thật (như ``SafetySupervisor``): mode hiện tại đọc từ DB, ghi trước, nối xích.
- Một người dùng (DEC-07): bỏ "người duyệt thứ hai khác người yêu cầu"; thay bằng **nhập lại mật
  khẩu** + **gõ đúng câu xác nhận** ``LIVE_CONFIRMATION``.
- Bật LIVE còn cần: ``live_unlocked`` (cấu hình), môi trường Binance **MAINNET** (DEC-08), kiểm khóa
  API đạt (DEC-09, SEC-04), dữ liệu không phải SAMPLE, đủ ``LIVE_CHECKLIST``.
- MOD-02: SHADOW/LIVE bị chặn khi dữ liệu SAMPLE; **không xác định được** nguồn dữ liệu → coi như
  SAMPLE (chặn).
- ``BACKTEST`` không phải chế độ chạy của dịch vụ (backtest chạy riêng, GĐ6) → không chuyển
  tới được.
- Mọi lần bị từ chối khi chuyển sang SHADOW/LIVE được ghi audit kèm lý do (case 0-C21, 0-C22).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from crypto_trading.common.enums import (
    MODES_BLOCKED_ON_SAMPLE,
    AuditOutcome,
    BinanceEnv,
    TradingMode,
)
from crypto_trading.common.ids import new_id
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.contracts.records import AuditEntry, ModeChange
from crypto_trading.storage.repository import INITIAL_MODE, SqlRepository

#: Câu người dùng phải gõ đúng (phân biệt hoa thường, không khoảng trắng thừa) để bật LIVE.
LIVE_CONFIRMATION = "BAT LIVE TIEN THAT"

#: Checklist trước LIVE (đặc tả 12). ``exchange_stop_loss_tested`` thay ``guardian_ea_tested`` của
#: bot vàng (SL nằm trên sàn — GĐ9). Mục đo được bằng máy sẽ do hệ thống tự kiểm (KN-23, GĐ10).
LIVE_CHECKLIST: tuple[str, ...] = (
    "reconciliation_clean",
    "required_sources_healthy",
    "kill_switch_tested",
    "exchange_stop_loss_tested",
    "risk_limits_approved",
    "model_versions_approved",
    "on_call_ready",
)


class ModeChangeError(RuntimeError):
    """Chuyển mode bị từ chối. ``reason`` là mã ngắn để ghi audit / hiển thị."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class LiveGates:
    """Các điều kiện ngoài Mode Manager, tiêm vào để test được. Mặc định đều **chặn**."""

    live_unlocked: bool = False
    binance_env: BinanceEnv = BinanceEnv.TESTNET
    #: SEC-04: kiểm quyền khóa API đạt (không quyền rút, có giới hạn IP, có Futures).
    api_key_ok: Callable[[], bool] = field(default=lambda: False)
    #: MOD-02: dữ liệu đang dùng có phải SAMPLE không. Ném lỗi / không rõ → coi như SAMPLE.
    data_is_sample: Callable[[], bool] = field(default=lambda: True)


def _safe_bool(fn: Callable[[], bool], *, on_error: bool) -> bool:
    try:
        v = fn()
    except Exception:
        return on_error
    return v if isinstance(v, bool) else on_error


class ModeManager:
    def __init__(
        self,
        repo: SqlRepository,
        gates: LiveGates | None = None,
        *,
        clock: Clock = utcnow,
    ) -> None:
        self._repo = repo
        self._gates = gates or LiveGates()
        self._clock = clock
        self._lock = threading.Lock()

    @property
    def mode(self) -> TradingMode:
        last = self._repo.last_mode_change()
        return last.to_mode if last else INITIAL_MODE

    def set_mode(
        self,
        to: TradingMode,
        *,
        actor: str,
        reason_code: str,
        reauthenticated: bool = False,
        confirmation: str | None = None,
        checklist: Mapping[str, bool] | None = None,
    ) -> ModeChange | None:
        to = TradingMode(to)
        with self._lock:
            last = self._repo.last_mode_change()
            current = last.to_mode if last else INITIAL_MODE
            if to is current:
                return None
            try:
                self._check(to, reauthenticated, confirmation, checklist or {})
            except ModeChangeError as e:
                self._audit_rejected(actor, current, to, e.reason)
                raise
            change = ModeChange(
                change_id=new_id("mc"),
                prev_change_id=last.change_id if last else None,
                from_mode=current,
                to_mode=to,
                reason_code=reason_code,
                actor=actor,
                at=self._clock(),
            )
            self._repo.append_mode(change)  # ghi trước; lỗi → mode (= DB) không đổi
            return change

    # --- kiểm ---------------------------------------------------------------------------------

    def _check(
        self,
        to: TradingMode,
        reauthenticated: bool,
        confirmation: str | None,
        checklist: Mapping[str, bool],
    ) -> None:
        g = self._gates
        if to is TradingMode.BACKTEST:
            raise ModeChangeError("BACKTEST_NOT_A_SERVICE_MODE",
                                  "BACKTEST chạy riêng, không phải chế độ của dịch vụ")
        if to in MODES_BLOCKED_ON_SAMPLE and _safe_bool(g.data_is_sample, on_error=True):
            raise ModeChangeError("SAMPLE_DATA",
                                  f"Không bật {to} khi dữ liệu là SAMPLE hoặc không xác định")
        if to is not TradingMode.LIVE:
            return
        if g.live_unlocked is not True:
            raise ModeChangeError("LIVE_LOCKED", "LIVE đang bị khóa bằng cấu hình")
        if g.binance_env is not BinanceEnv.MAINNET:
            raise ModeChangeError("NOT_MAINNET", "LIVE chỉ bật được khi môi trường là MAINNET")
        if not _safe_bool(g.api_key_ok, on_error=False):
            raise ModeChangeError("API_KEY_CHECK_FAILED",
                                  "Khóa API chưa đạt kiểm tra (quyền rút / giới hạn IP / Futures)")
        if reauthenticated is not True:
            raise ModeChangeError("REAUTH_REQUIRED", "Bật LIVE cần nhập lại mật khẩu")
        if confirmation != LIVE_CONFIRMATION:
            raise ModeChangeError("CONFIRMATION_MISMATCH",
                                  f"Phải gõ đúng câu xác nhận: {LIVE_CONFIRMATION}")
        missing = [item for item in LIVE_CHECKLIST if checklist.get(item) is not True]
        if missing:
            raise ModeChangeError("CHECKLIST_INCOMPLETE",
                                  f"Checklist LIVE chưa đạt: {', '.join(missing)}")

    def _audit_rejected(self, actor: str, current: TradingMode, to: TradingMode,
                        reason: str) -> None:
        try:
            self._repo.append_audit(AuditEntry(
                at=self._clock(), actor=actor, action="mode.change",
                outcome=AuditOutcome.REJECTED,
                payload={"from": current.value, "to": to.value, "reason": reason},
            ))
        except Exception:
            pass  # ghi audit lỗi không được làm đổi kết quả từ chối
