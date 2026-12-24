"""Ghép số dư, lịch sử của sàn và hồ sơ rủi ro thành sổ lãi lỗ đang dùng (MAN-05)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from crypto_trading.account.feed import AccountFeed, AccountStatus, ReadProblem
from crypto_trading.account.ledger import loss_book
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import Clock
from crypto_trading.contracts.account_ledger import LossBook
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.risk.budget import week_start

log = logging.getLogger("crypto_trading.account")


class LedgerView(Contract):
    #: Như tài khoản; không có ``EMPTY`` (số dư 0 vẫn tính được sổ).
    status: AccountStatus
    env: BinanceEnv | None = None
    problem: ReadProblem | None = None
    #: Chỉ có khi ``OK``.
    book: LossBook | None = None


class LossBooks:
    def __init__(self, feed: AccountFeed, profiles: Callable[[], Sequence[RiskProfile]], *,
                 clock: Clock) -> None:
        """``profiles``: theo phiên bản tăng dần."""
        self._feed, self._profiles, self._clock = feed, profiles, clock
        self._last: Sequence[RiskProfile] = ()
        self._error = False

    def view(self) -> LedgerView:
        S, account = AccountStatus, self._feed.view()
        env = self._feed.env
        if account.account is None:
            return LedgerView(status=account.status, env=env, problem=account.problem)
        facts, error = self._feed.history()
        now = self._clock()
        if facts is None or week_start(now) < facts.start:  # vế sau: đồng hồ máy lùi qua thứ Hai
            return LedgerView(status=S.PENDING if error is None else S.UNREADABLE, env=env,
                              problem=error[0] if error is not None else None)
        return LedgerView(status=S.OK, env=env, problem=error[0] if error is not None else None,
                          book=loss_book(facts, account.account, self._read_profiles(), now))

    def _read_profiles(self) -> Sequence[RiskProfile]:
        """DB hỏng thì dùng hồ sơ đọc được lần cuối: không được vì vậy mà mất cảnh báo chạm mức."""
        try:
            self._last, self._error = self._profiles(), False
        except Exception as e:  # noqa: BLE001
            if not self._error:
                log.warning("không đọc được hồ sơ rủi ro", extra={"error_type": type(e).__name__})
            self._error = True
        return self._last
