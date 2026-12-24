"""Phần nói về lệnh người dùng tự đánh trong tin tóm tắt 07:00 (MAN-06)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from crypto_trading.account.books import LedgerView
from crypto_trading.account.review import DayResult, Reviews
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.notify import texts

log = logging.getLogger("crypto_trading.alerts")


def _result(name: str, r: DayResult) -> str:
    if not r.any:
        return f"• {name}: không có lệnh nào."
    # Số nhỏ hơn mức hiện được thì bỏ, không ghi "0".
    cost = [f"phí {texts.money(-r.fees)} USDT"] if r.fees < 0 else []
    if r.funding:
        cost.append(f"funding {'trả' if r.funding < 0 else 'nhận'} "
                    f"{texts.money(abs(r.funding))} USDT")
    return (f"• {name}: " + (f"đóng {r.closed} lệnh" if r.closed else "chưa đóng lệnh nào")
            + f", {texts.result(r.result)}"
            + (f" (đã tính {', '.join(cost)})." if cost else ".")
            + (" Còn thiếu khoản tính bằng đồng khác, chưa quy ra USDT được." if r.unpriced
               else ""))


class MyDay:
    def __init__(self, reviews: Reviews, ledger: Callable[[], LedgerView],
                 holding: Callable[[], str | None], env: BinanceEnv) -> None:
        self._reviews, self._ledger, self._holding, self._env = reviews, ledger, holding, env

    def ready(self, now: datetime) -> bool:
        try:
            return self._reviews.ready(now)
        except Exception as e:  # noqa: BLE001 — không được giữ tin tóm tắt lại
            log.error("không xem được lịch sử lệnh", extra={"error_type": type(e).__name__})
            return True

    def lines(self, now: datetime) -> list[str]:
        where = "tài khoản thử" if self._env is BinanceEnv.TESTNET else "tài khoản thật"
        out = ["", f"💰 Lệnh bạn tự đánh, {where}:"]
        if self._reviews.ready(now):
            day, week = self._reviews.before(now)
            out.append(_result("24 giờ qua", day))
            if week is not None:
                out.append(_result("Tuần vừa hết", week))
        else:
            out.append("• Chưa đọc đủ lịch sử nên chưa tổng kết được 24 giờ qua.")
        book = self._ledger().book
        if book is not None:
            out.append(f"• Còn được lỗ: hôm nay {texts.ratio(book.day.left)} USDT, tuần này "
                       f"{texts.ratio(book.week.left)} USDT."
                       + ("" if book.complete else " Số này có thể còn thiếu."))
        if holding := self._holding():
            out.append(holding)
        return out
