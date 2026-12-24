"""Luồng nền đọc tài khoản (MAN-03). Quy tắc hiện số: ``docs/thiet-ke/24-doc-tai-khoan.md``.

Chỉ ghi DB lịch sử số dư (MAN-05) và từng lần khớp (MAN-06), không đụng Safety (trừ 418: guard chung
của host HALT như mọi nơi khác). Log chỉ có mã lỗi, không có số dư hay vị thế.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from enum import StrEnum, unique

from binance_gateway.client import BinanceReadClient
from binance_gateway.errors import (
    ClockNotSyncedError,
    GatewayError,
    IpBannedError,
    RateLimitedError,
)

from crypto_trading.account.fills import FillFeed, FillState
from crypto_trading.account.income import IncomeFeed, TooManyRows, account_id
from crypto_trading.account.ledger import Facts
from crypto_trading.account.parse import Funding, funding
from crypto_trading.account.reader import (
    AccountReader,
    BadData,
    Mismatch,
    TooManyPositions,
    weight,
)
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import Clock, UtcDatetime, utcnow
from crypto_trading.config.account import AccountSetup
from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.contracts.account import AccountSnapshot
from crypto_trading.contracts.base import Contract
from crypto_trading.security.api_key_check import (
    KeyCheckResult,
    KeyCheckStatus,
    evaluate_view_key,
)
from crypto_trading.storage.account_income import IncomeStore
from crypto_trading.storage.account_trades import TradeStore

log = logging.getLogger("crypto_trading.account")

EVERY = 10.0
#: Trần lượt mỗi phút của riêng phần này; nhiều cặp thì đọc thưa ra. Vừa đủ để ít cặp vẫn đọc được
#: 10 giây một lần trong lúc hỏi thêm lịch sử lãi lỗ (30 lượt).
WEIGHT_PER_MINUTE = 330
FRESH = timedelta(seconds=60)
MAX_RETRY = 60.0
#: Sai khóa thì hỏi thưa: gửi mãi khóa sai có thể bị sàn cấm IP.
REJECTED_RETRY = 300.0
KEY_EVERY, KEY_RETRY = timedelta(hours=1), timedelta(minutes=5)
SYNC_EVERY = timedelta(minutes=5)
#: Funding dự kiến của các cặp đang giữ (MAN-04); cũ quá thì coi như không biết.
FUNDING_EVERY, FUNDING_FRESH = timedelta(minutes=5), timedelta(minutes=15)
FUNDING_RETRY = timedelta(minutes=1)


@unique
class AccountStatus(StrEnum):
    OFF = "OFF"
    BAD_CONFIG = "BAD_CONFIG"
    PENDING = "PENDING"
    KEY_UNSAFE = "KEY_UNSAFE"
    OK = "OK"
    EMPTY = "EMPTY"
    UNREADABLE = "UNREADABLE"


@unique
class ReadProblem(StrEnum):
    KEY_REJECTED = "KEY_REJECTED"
    KEY_UNKNOWN = "KEY_UNKNOWN"  # chưa kiểm được quyền khóa
    CLOCK = "CLOCK"
    BUSY = "BUSY"  # 429, đang lùi, gần hết lượt
    IP_BANNED = "IP_BANNED"
    NETWORK = "NETWORK"
    MISMATCH = "MISMATCH"
    TOO_MANY = "TOO_MANY"
    BAD_DATA = "BAD_DATA"
    LATE = "LATE"  # quá lâu chưa đọc xong lần nào
    OTHER = "OTHER"


class AccountView(Contract):
    status: AccountStatus
    setup: AccountSetup
    env: BinanceEnv | None = None
    #: Lần đọc gần nhất hỏng vì gì; có thể có cả khi ``OK`` (số liệu trước đó còn mới).
    problem: ReadProblem | None = None
    #: Mã gốc hoặc tên trường, để tra khi cần.
    detail: str | None = None
    #: Quyền khóa sai (``KEY_UNSAFE``) và quyền thừa.
    key_reasons: tuple[str, ...] = ()
    key_warnings: tuple[str, ...] = ()
    #: ``None`` = chưa kiểm được (Testnet không có đường kiểm).
    key_checked_at: UtcDatetime | None = None
    last_read_at: UtcDatetime | None = None
    #: Chỉ có khi ``OK`` hoặc ``EMPTY``.
    account: AccountSnapshot | None = None


def classify(e: Exception) -> tuple[ReadProblem, str]:
    P = ReadProblem
    if isinstance(e, BadData):
        return P.BAD_DATA, str(e)
    if isinstance(e, Mismatch):
        return P.MISMATCH, "MISMATCH"
    if isinstance(e, (TooManyPositions, TooManyRows)):
        return P.TOO_MANY, "TOO_MANY"
    if not isinstance(e, GatewayError):
        return P.OTHER, type(e).__name__
    if isinstance(e, IpBannedError):
        return P.IP_BANNED, e.code
    if isinstance(e, RateLimitedError):
        return P.BUSY, e.code
    if isinstance(e, ClockNotSyncedError) or e.code == "TIMESTAMP_OUT_OF_WINDOW":
        return P.CLOCK, e.code
    if e.code in ("KEY_REJECTED", "INVALID_SIGNATURE"):
        return P.KEY_REJECTED, e.code
    if e.code in ("TIMEOUT", "NETWORK_ERROR") or (e.http_status or 0) >= 500:
        return P.NETWORK, e.code
    return (P.BAD_DATA if e.code == "BAD_ACCOUNT_DATA" else P.OTHER), e.code


class AccountFeed:
    def __init__(self, env: BinanceEnv, credentials: BinanceCredentials, fapi: BinanceReadClient,
                 sapi: BinanceReadClient | None, *, clock: Clock = utcnow,
                 pause: Callable[[float], object] | None = None,
                 store: IncomeStore | None = None, trades: TradeStore | None = None) -> None:
        """``sapi``: để kiểm quyền khóa; bắt buộc với MAINNET, Testnet không có."""
        if env is BinanceEnv.MAINNET and sapi is None:
            raise ValueError("MAINNET phải kiểm quyền khóa")
        self._env, self._keys, self._fapi, self._sapi = env, credentials, fapi, sapi
        self._clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._reader = AccountReader(fapi, credentials, env, clock=clock,
                                     pause=pause or self._stop.wait)
        self._lock = threading.Lock()
        self._snapshot: AccountSnapshot | None = None
        self._problem: tuple[ReadProblem, str] | None = None
        self._key = KeyCheckResult(KeyCheckStatus.NOT_APPLICABLE if sapi is None
                                   else KeyCheckStatus.UNKNOWN)
        self._key_at: datetime | None = None
        self._key_next: datetime | None = None
        self._failures = 0
        self._income = IncomeFeed(fapi, credentials, env, clock=clock, store=store)
        self._fills = FillFeed(fapi, credentials, env, trades, clock=clock) \
            if store is not None and trades is not None else None
        #: Gọi sau mỗi lần đọc trọn, trong luồng này (``EntryWatch.look``).
        self.on_read: Callable[[AccountSnapshot], None] | None = None
        self._on_read_error: str | None = None
        self._funding: dict[str, tuple[Funding | None, datetime]] = {}
        self._funding_next: dict[str, datetime] = {}

    # --- xem ---------------------------------------------------------------------------------

    def view(self) -> AccountView:
        S = AccountStatus
        now = self._clock()
        with self._lock:
            snap, problem, key, key_at = self._snapshot, self._problem, self._key, self._key_at
        fresh = snap is not None and timedelta(0) <= now - snap.read_at <= FRESH
        if key.status is KeyCheckStatus.FAILED:  # số đọc bằng khóa này trước đó cũng thôi hiện
            status, fresh = S.KEY_UNSAFE, False
        elif snap is not None and fresh:
            status = S.EMPTY if snap.empty else S.OK
        elif snap is None and problem is None:
            status = S.PENDING
        else:
            status = S.UNREADABLE
            problem = problem or (ReadProblem.LATE, "LATE")
        return AccountView(
            status=status, setup=AccountSetup.READY, env=self._env,
            problem=problem[0] if problem else None, detail=problem[1] if problem else None,
            key_reasons=key.reasons if status is S.KEY_UNSAFE else (), key_warnings=key.warnings,
            key_checked_at=key_at, last_read_at=snap.read_at if snap is not None else None,
            account=snap if fresh else None)

    @property
    def env(self) -> BinanceEnv:
        return self._env

    def funding(self, symbol: str) -> tuple[Funding | None, datetime] | None:
        """Funding dự kiến của một cặp đang giữ (``None`` bên trong: hợp đồng không có funding) và
        lúc hỏi. ``None``: chưa hỏi được hoặc đã cũ."""
        with self._lock:
            got = self._funding.get(symbol)
        return got if got is not None \
            and timedelta(0) <= self._clock() - got[1] <= FUNDING_FRESH else None

    def history(self) -> tuple[Facts | None, tuple[ReadProblem, str] | None]:
        """Lịch sử số dư tuần này (MAN-05), và lỗi của lần đọc gần nhất nếu có."""
        facts, error = self._income.facts()
        return facts, classify(error) if error is not None else None

    @property
    def account(self) -> str:
        """Dấu của khóa, để tra lịch sử trong DB."""
        return account_id(self._keys)

    @property
    def saved_at(self) -> datetime | None:
        """Mọi dòng lãi lỗ tới lúc này đã nằm trong DB."""
        return self._income.saved_at

    @property
    def fills(self) -> FillState | None:
        return self._fills.state if self._fills is not None else None

    # --- chạy --------------------------------------------------------------------------------

    def run_once(self) -> float:
        """Đọc một lần; trả số giây chờ tới lần sau. Không ném lỗi."""
        try:
            self._sync_clock()
            if not self._key_allowed():
                return self._failed(ReadProblem.KEY_UNKNOWN, self._key.reasons[0]) \
                    if self._key.status is KeyCheckStatus.UNKNOWN else REJECTED_RETRY
            snap = self._reader.read()
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết
            return self._failed(*classify(e))
        with self._lock:
            self._snapshot, recovered, self._problem = snap, self._problem is not None, None
        self._failures = 0
        if recovered:
            log.info("đọc lại được tài khoản")
        self._read_funding({p.symbol for p in snap.positions})
        cost = weight(len({p.symbol for p in snap.positions})) + self._income.update(snap)
        if self._fills is not None:
            cost += self._fills.update(snap, self.saved_at)
        self._tell(snap)
        return max(EVERY, cost * 60 / WEIGHT_PER_MINUTE)

    def _tell(self, snap: AccountSnapshot) -> None:
        if self.on_read is None:
            return
        try:
            self.on_read(snap)
            self._on_read_error = None
        except Exception as e:  # noqa: BLE001
            if self._on_read_error != (name := type(e).__name__):
                log.warning("chưa xét được luật lúc vào lệnh", extra={"error_type": name})
            self._on_read_error = name

    def _read_funding(self, held: set[str]) -> None:
        """Hỏng thì chỉ mất phần funding, không làm hỏng lần đọc tài khoản."""
        with self._lock:
            self._funding = {s: v for s, v in self._funding.items() if s in held}
        self._funding_next = {s: t for s, t in self._funding_next.items() if s in held}
        for symbol in sorted(held):
            now = self._clock()
            old = self._funding.get(symbol)
            passed = old is not None and old[0] is not None and old[1] < old[0].due_at <= now
            due = self._funding_next.get(symbol, now)
            if not passed and timedelta(0) < due - now <= FUNDING_EVERY:
                continue
            try:
                got = funding(self._fapi.premium_index(symbol), symbol)
            except Exception as e:  # noqa: BLE001
                self._funding_next[symbol] = now + FUNDING_RETRY
                log.warning("chưa đọc được funding của cặp đang giữ",
                            extra={"detail": classify(e)[1]})
                if isinstance(e, (IpBannedError, RateLimitedError)):
                    return
                continue
            self._funding_next[symbol] = now + FUNDING_EVERY
            with self._lock:
                self._funding[symbol] = (got, now)

    def _sync_clock(self) -> None:
        sc, now = self._fapi.server_clock, self._clock()
        if (sc.status() != "OK" or sc.sample is None
                or not timedelta(0) <= now - sc.sample.measured_at < SYNC_EVERY):
            self._fapi.sync_time()

    def _key_allowed(self) -> bool:
        """Kiểm quyền khóa khi tới hạn. Đã từng đạt mà lần này không hỏi được → dùng kết quả cũ."""
        if self._sapi is None:
            return True
        now = self._clock()
        if self._key_next is None or now >= self._key_next:
            try:
                result = evaluate_view_key(self._sapi.api_restrictions(
                    self._keys.api_key, self._keys.api_secret))
            except (IpBannedError, ClockNotSyncedError):
                raise
            except GatewayError as e:
                if classify(e)[0] is ReadProblem.KEY_REJECTED:
                    raise
                result = KeyCheckResult(KeyCheckStatus.UNKNOWN, (e.code,))
            known = result.status is not KeyCheckStatus.UNKNOWN
            # Chưa biết gì về khóa thì hỏi lại ngay ở lượt sau (đã giãn dần theo số lần hỏng).
            self._key_next = now + (KEY_EVERY if result.ok else KEY_RETRY if known or self._key.ok
                                    else timedelta(0))
            if known or self._key.status is KeyCheckStatus.UNKNOWN:
                if result.status is KeyCheckStatus.FAILED \
                        and self._key.status is not KeyCheckStatus.FAILED:
                    log.error("khóa xem tài khoản có quyền không được phép, không đọc nữa",
                              extra={"reasons": list(result.reasons)})
                with self._lock:
                    self._key = result
                    self._key_at = now if known else self._key_at
        return self._key.ok

    def _failed(self, problem: ReadProblem, detail: str) -> float:
        self._failures += 1
        with self._lock:
            changed, self._problem = self._problem != (problem, detail), (problem, detail)
        if changed:
            log.warning("chưa đọc được tài khoản",
                        extra={"problem": problem.value, "detail": detail})
        if problem is ReadProblem.KEY_REJECTED:
            return REJECTED_RETRY
        return min(EVERY * 2 ** min(self._failures - 1, 10), MAX_RETRY)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._stop.wait(self.run_once())

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-account", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        for c in (self._fapi, self._sapi):
            if c is not None:
                c.close()
