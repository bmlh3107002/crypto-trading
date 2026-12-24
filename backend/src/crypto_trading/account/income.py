"""Đọc lịch sử số dư của tuần này và cất lại (MAN-05). Chạy trong luồng của ``AccountFeed``.

Mỗi lần đọc **cả tuần**, không cộng dồn từ lần trước: dòng sàn ghi trễ hay lần đọc hỏng không để lại
lỗ hổng. Bình thường 5 phút một lần; số dư vừa đổi thì đọc ngay.

DB chỉ để cất (sàn giữ có 3 tháng). DB hỏng không ảnh hưởng con số đang dùng.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from binance_gateway.client import MAX_INCOME, READ_ONLY_PATHS, BinanceReadClient
from binance_gateway.errors import IpBannedError, RateLimitedError

from crypto_trading.account import parse
from crypto_trading.account.ledger import DUST, TRADING, USDT, Facts, opening
from crypto_trading.account.parse import BadData, Income
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import Clock, ensure_utc, floor_epoch_ms
from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.contracts.account import AccountSnapshot
from crypto_trading.risk.budget import day_start, week_start
from crypto_trading.storage.account_income import IncomeStore

log = logging.getLogger("crypto_trading.account")

EVERY = timedelta(minutes=5)
#: Lâu hơn chừng này chưa đọc lại được thì số lãi lỗ không còn dùng.
FRESH = timedelta(minutes=15)
#: Số dư chưa khớp với các dòng: hỏi dày trong ``QUICK`` lần đầu, rồi thưa ra.
SOON, QUICK, LATER = timedelta(seconds=10), 12, timedelta(minutes=1)
RETRY_MAX = timedelta(minutes=5)
#: ``số dư − tổng các dòng`` đứng yên chừng này thì mới dùng làm mốc.
SETTLE = timedelta(seconds=60)
#: Một lần đọc tối đa chừng này trang, mỗi trang 1.000 dòng.
MAX_PAGES, FILL_PAGES = 5, 2
#: Sàn giữ 3 tháng. Đọc bù lùi thêm một ngày, phòng dòng ghi trễ lúc app tắt.
KEEP, OVERLAP = timedelta(days=89), timedelta(days=1)
STORE_RETRY = timedelta(minutes=5)
#: Ngày vừa hết coi là đã ghi xong sau chừng này: sàn có thể ghi trễ vài giây.
DAY_LAG = timedelta(seconds=30)
_MS, _AHEAD = timedelta(milliseconds=1), timedelta(minutes=1)


class TooManyRows(RuntimeError):
    """Nhiều dòng hơn mức một lần đọc: không đọc trọn được, nên không dùng phần đã đọc."""


@dataclass(frozen=True)
class _Mark:
    value: Decimal
    since: datetime


def account_id(credentials: BinanceCredentials) -> str:
    """Dấu của khóa API, để hai tài khoản không chung một sổ. Không suy ngược ra khóa được."""
    return hashlib.sha256(credentials.api_key.reveal().encode()).hexdigest()[:16]


class IncomeFeed:
    def __init__(self, client: BinanceReadClient, credentials: BinanceCredentials, env: BinanceEnv,
                 *, clock: Clock, store: IncomeStore | None = None) -> None:
        self._client, self._env, self._clock, self._store = client, env, clock, store
        self._keys = (credentials.api_key, credentials.api_secret)
        self._account = account_id(credentials)
        self._facts: Facts | None = None
        self._error: Exception | None = None
        self._mark: _Mark | None = None
        self._mark_start: datetime | None = None
        self._balances: dict[str, Decimal] = {}
        self._day: datetime | None = None
        self._next: datetime | None = None
        self._failures = self._odd = 0
        self._used = 0
        # Phần cất DB.
        self._saved: set[tuple[str, ...]] = set()
        self._filled_to: datetime | None = None
        self._store_next: datetime | None = None
        self._store_error: str | None = None
        #: Mọi dòng tới lúc này đã nằm trong DB; ``None`` = chưa đủ lần nào.
        self.saved_at: datetime | None = None

    # --- xem ---------------------------------------------------------------------------------

    def facts(self) -> tuple[Facts | None, Exception | None]:
        """Lịch sử còn dùng được, và lỗi của lần đọc gần nhất nếu có."""
        f, now = self._facts, self._clock()
        ok = f is not None and timedelta(0) <= now - f.read_at <= FRESH
        return (f if ok else None), self._error

    # --- một nhịp ----------------------------------------------------------------------------

    def update(self, a: AccountSnapshot) -> int:
        """Gọi sau mỗi lần đọc trọn tài khoản. Trả số lượt đã dùng. Không ném lỗi: phần này hỏng
        không được làm mất số dư, vị thế và cảnh báo thiếu SL."""
        self._used, now = 0, self._clock()
        balances = {USDT: a.wallet} | {b.asset: b.wallet for b in a.other_assets}
        start = week_start(now)
        # Sang ngày mới cũng đọc lại: tin 07:00 cần đủ mọi dòng của ngày vừa hết (MAN-06).
        changed = balances != self._balances or start != self._mark_start \
            or self._day != day_start(now - DAY_LAG)
        wait = self._next is not None and timedelta(0) < self._next - now <= RETRY_MAX
        if wait and (self._failures or not changed):
            return 0
        try:
            rows, rest = self._read(start, now + _AHEAD, MAX_PAGES)
            if rest is not None:
                raise TooManyRows
            prices = self._prices(rows)
        except Exception as e:  # noqa: BLE001
            self._failed(e, now)
            return self._used
        if self._error is not None:
            log.info("đọc lại được lịch sử lãi lỗ")
        self._failures, self._error, self._balances = 0, None, balances
        self._day = day_start(now - DAY_LAG)
        if changed:
            self._odd = 0
        settled = self._settle(start, rows, prices, opening(a.wallet, rows), now)
        self._odd = 0 if settled else self._odd + 1
        self._next = now + (EVERY if settled else SOON if self._odd <= QUICK else LATER)
        if self._store is not None:
            self._keep(start, rows, now)
        return self._used

    def _failed(self, e: Exception, now: datetime) -> None:
        self._failures += 1
        self._next = now + min(SOON * 2 ** min(self._failures - 1, 10), RETRY_MAX)
        if type(e) is not type(self._error):
            log.warning("chưa đọc được lịch sử lãi lỗ", extra={
                "error_type": type(e).__name__, "detail": getattr(e, "code", None)})
        self._error = e

    def _settle(self, start: datetime, rows: tuple[Income, ...], prices: dict[str, Decimal],
                value: Decimal, now: datetime) -> bool:
        """``True``: mốc đầu tuần đã có và số dư khớp với các dòng.

        Số dư và lịch sử đọc ở hai lần gọi, lệnh có thể khớp ở giữa: mốc chỉ dùng khi đã đứng yên.
        Sang tuần mới thì mốc cũ vẫn dùng tới khi có mốc mới."""
        if self._facts is not None and self._facts.start == start:
            self._facts = Facts(start, rows, self._facts.opening, prices, now)
            return abs(value - self._facts.opening) <= DUST
        if self._mark is None or self._mark_start != start \
                or abs(self._mark.value - value) > DUST or now < self._mark.since:
            self._mark, self._mark_start = _Mark(value, now), start
        if now - self._mark.since < SETTLE:
            return False
        self._facts = Facts(start, rows, self._mark.value, prices, now)
        return True

    # --- đọc sàn -----------------------------------------------------------------------------

    def _read(self, start: datetime, end: datetime, pages: int
              ) -> tuple[tuple[Income, ...], datetime | None]:
        """Các dòng trong khoảng, cũ → mới, và ``None`` nếu đã đủ. Hết số trang mà chưa đủ thì trả
        mọi dòng **trước** một mốc, kèm mốc đó để lần sau đọc tiếp."""
        found: dict[tuple[str, ...], Income] = {}
        at = start
        for _ in range(pages):
            self._used += READ_ONLY_PATHS["/fapi/v1/income"]
            page = [parse.income(r) for r in parse.rows(self._client.income(
                *self._keys, start_ms=floor_epoch_ms(at), end_ms=floor_epoch_ms(end)), "income")]
            for r in page:
                if not start <= r.at <= end:
                    raise BadData("time")
                if found.setdefault(r.key, r) != r:
                    raise BadData("tranId")  # một mã hai nội dung: không biết tin dòng nào
            if len(page) < MAX_INCOME:
                return tuple(sorted(found.values(), key=lambda r: (r.at, r.key))), None
            last = max(r.at for r in page)
            if last <= at:  # cả trang cùng một thời điểm: hỏi tiếp cũng ra đúng trang này
                break
            at = last
        # Trang cuối có thể cắt ngang một thời điểm: bỏ các dòng ở đúng lúc đó, lần sau đọc lại.
        return tuple(sorted((r for r in found.values() if r.at < at),
                            key=lambda r: (r.at, r.key))), at

    def _prices(self, rows: tuple[Income, ...]) -> dict[str, Decimal]:
        """Giá để quy phí, lãi lỗ bằng đồng khác ra USDT. Không hỏi được thì dùng giá lần trước;
        chưa có lần nào thì để trống, sổ sẽ nói là chưa quy đổi được."""
        old = dict(self._facts.prices) if self._facts is not None else {}
        out: dict[str, Decimal] = {}
        for asset in sorted({r.asset for r in rows if r.kind in TRADING} - {USDT}):
            try:
                self._used += READ_ONLY_PATHS["/fapi/v1/premiumIndex"]
                got = self._client.premium_index(asset + USDT)
                if got.get("symbol") != asset + USDT or (price := parse.num(got, "markPrice")) <= 0:
                    raise BadData("markPrice")
                out[asset] = price
            except (IpBannedError, RateLimitedError):
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("chưa hỏi được giá để quy đổi phí",
                            extra={"error_type": type(e).__name__})
                if asset in old:
                    out[asset] = old[asset]
        return out

    # --- cất vào DB --------------------------------------------------------------------------

    def _keep(self, start: datetime, rows: tuple[Income, ...], now: datetime) -> None:
        """Ghi theo đúng thứ tự thời gian: đọc bù các tuần trước xong mới ghi tuần này. Nhờ vậy dòng
        mới nhất trong DB luôn có nghĩa là "đã đủ tới đây", tắt giữa chừng cũng không sót."""
        if self._store_next is not None and timedelta(0) < self._store_next - now <= STORE_RETRY:
            return
        self._store_next = None
        try:
            if self._filled_to is None:
                last, oldest = self._store.last_at(self._env, self._account), day_start(now - KEEP)
                self._filled_to = max(ensure_utc(last) - OVERLAP, oldest) if last else oldest
            if self._filled_to < start:
                old, rest = self._read(self._filled_to, start - _MS, FILL_PAGES)
                if rest == self._filled_to:
                    raise TooManyRows
                self._store.add(self._env, self._account, old)
                self._filled_to = rest or start
                if rest is not None:
                    return
            new = [r for r in rows if r.key not in self._saved]
            self._store.add(self._env, self._account, new)
            self._saved, self.saved_at = {r.key for r in rows}, now
        except Exception as e:  # noqa: BLE001
            self._store_next = now + STORE_RETRY
            if self._store_error != type(e).__name__:
                log.warning("chưa cất được lịch sử lãi lỗ", extra={"error_type": type(e).__name__})
            self._store_error = type(e).__name__
        else:
            self._store_error = None
