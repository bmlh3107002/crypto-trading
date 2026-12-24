"""Lúc người dùng vừa vào một lệnh thì có vướng luật nào không (MAN-06). Ghi lại để nhìn lại về sau;
cảnh báo ngay lúc đó là việc của ``notify/held.py``.

Chỉ xét lệnh mà bot **thấy lúc mở**: lần đọc trước không có, lần đọc này có. Bot vừa bật, hoặc vừa
mất kết nối, mà đã thấy lệnh thì không biết nó vào lúc nào → không ghi, không đoán.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_UP, Decimal

from crypto_trading.common.enums import Side
from crypto_trading.contracts.account import AccountPosition, AccountSnapshot, Protection
from crypto_trading.contracts.account_ledger import LossBook
from crypto_trading.contracts.risk_profile import RiskSettings
from crypto_trading.risk import policy
from crypto_trading.risk.check import NOT_FOR_MANUAL, UNKNOWN
from crypto_trading.risk.open_risk import (
    liquidation_too_close,
    open_risk,
    position_loss,
    stop_and_liquidation,
)
from crypto_trading.safety.entry_gate import EntryBlock
from crypto_trading.storage.account_trades import Entry

log = logging.getLogger("crypto_trading.account")

#: DEC-75: có một phút để đặt SL.
SETTLE = timedelta(minutes=1)
#: Hai lần đọc cách nhau quá chừng này thì không chắc lệnh vào lúc nào.
LOST = timedelta(seconds=60)
#: Ghi DB hỏng thì thử lại trong chừng này rồi thôi.
KEEP_TRYING = timedelta(minutes=30)

DAY_LIMIT, WEEK_LIMIT, LEDGER = "DAY_LIMIT", "WEEK_LIMIT", "LEDGER"
NO_STOP, OVER_RISK, OVER_TOTAL = "NO_STOP", "OVER_RISK", "OVER_TOTAL"
LIQ_CLOSE, OVER_LEVERAGE, RISK = "LIQ_CLOSE", "OVER_LEVERAGE", "RISK"
#: Các mã xét ở phút thứ nhất, không phải ngay lúc vào.
SETTLED = frozenset({NO_STOP, OVER_RISK, OVER_TOTAL, LIQ_CLOSE, OVER_LEVERAGE, RISK})


@dataclass
class _Fresh:
    seen_at: datetime
    broken: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    settled: bool = False
    #: Phần trăm vốn có thể mất, làm tròn lên.
    share: Decimal | None = None


@dataclass(frozen=True)
class EntrySources:
    blocks: Callable[[], Sequence[EntryBlock]]
    #: Sổ lãi lỗ đang dùng; ``None`` = chưa có.
    book: Callable[[], LossBook | None]
    profile: Callable[[], RiskSettings | None]
    save: Callable[[Entry], None]


class EntryWatch:
    def __init__(self, src: EntrySources) -> None:
        self._src = src
        self._last: AccountSnapshot | None = None
        #: Sổ lãi lỗ ở lần đọc trước: đúng tình trạng ngay **trước** khi vào lệnh.
        self._book: LossBook | None = None
        self._fresh: dict[tuple[str, Side], _Fresh] = {}
        self._waiting: list[Entry] = []

    def look(self, a: AccountSnapshot) -> None:
        """Gọi sau mỗi lần đọc trọn tài khoản."""
        last, self._last = self._last, a
        book, self._book = self._book, None
        held = {(p.symbol, p.side): p for p in a.positions}
        if last is None or not timedelta(0) <= a.read_at - last.read_at <= LOST:
            self._fresh = {}
        else:
            for k in held.keys() - {(p.symbol, p.side) for p in last.positions}:
                self._fresh[k] = self._at_entry(k[0], a.read_at, book)
        for k, f in list(self._fresh.items()):
            p = held.get(k)
            if p is not None and a.read_at - f.seen_at < SETTLE:
                continue
            if p is not None:  # đóng trong một phút đầu thì chưa xét được SL
                self._after_a_minute(p, a, f)
            del self._fresh[k]
            self._waiting.append(Entry(k[0], k[1], f.seen_at, {
                "broken": _once(f.broken), "unknown": _once(f.unknown), "settled": f.settled,
                "share": str(f.share) if f.share is not None else None}))
        self._write(a.read_at)
        self._book = self._src.book()

    def _at_entry(self, symbol: str, at: datetime, book: LossBook | None) -> _Fresh:
        f = _Fresh(at)
        for b in self._src.blocks():
            if b.symbol in (None, symbol) and b.reason not in NOT_FOR_MANUAL:
                (f.unknown if b.reason in UNKNOWN else f.broken).append(b.reason.value)
        if book is None or not book.complete:
            f.unknown.append(LEDGER)
        if book is not None:
            f.broken += [code for code, p in ((DAY_LIMIT, book.day), (WEEK_LIMIT, book.week))
                         if p.hit and at < p.until]
        return f

    def _after_a_minute(self, p: AccountPosition, a: AccountSnapshot, f: _Fresh) -> None:
        f.settled = True
        try:
            profile, known = self._src.profile(), True
        except Exception as e:  # noqa: BLE001
            log.warning("không đọc được hồ sơ rủi ro", extra={"error_type": type(e).__name__})
            profile, known = None, False
        if p.protection is not Protection.FULL:
            f.broken.append(NO_STOP)
        if (far := stop_and_liquidation(p)) is not None and liquidation_too_close(*far):
            f.broken.append(LIQ_CLOSE)
        if p.leverage > (profile.max_leverage if profile is not None else policy.MAX_LEVERAGE):
            f.broken.append(OVER_LEVERAGE)
        equity = min(a.wallet, profile.paper_capital) if profile is not None else a.wallet
        each = profile.risk_percent if profile is not None else policy.MAX_RISK_PERCENT
        whole = profile.open_risk_percent if profile is not None \
            else policy.MAX_OPEN_RISK_PERCENT
        loss, total = position_loss(p, a.wallet, policy.COSTS), open_risk(a, policy.COSTS)
        if not known or loss is None or equity <= 0:
            f.unknown.append(RISK)
            return
        f.share = (loss / equity * 100).quantize(Decimal("0.01"), ROUND_UP)
        if loss * 100 > each * equity:
            f.broken.append(OVER_RISK)
        # Một lệnh thì hai mức là một; nhiều lệnh thì xét thêm tổng (DEC-36).
        if len(a.positions) > 1:
            if total.total * 100 > whole * equity:
                f.broken.append(OVER_TOTAL)
            elif total.partial:
                f.unknown.append(RISK)

    def _write(self, now: datetime) -> None:
        keep = []
        for e in self._waiting:
            try:
                self._src.save(e)
            except Exception as x:  # noqa: BLE001
                log.warning("chưa ghi được luật lúc vào lệnh",
                            extra={"error_type": type(x).__name__})
                if timedelta(0) <= now - e.seen_at <= KEEP_TRYING:
                    keep.append(e)
        self._waiting = keep


def _once(codes: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(codes))
