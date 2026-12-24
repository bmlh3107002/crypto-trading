"""Tin về lệnh bot tự đặt bằng tiền giả (EXE-06). Mẫu tin người dùng đã duyệt:
``docs/thiet-ke/14-thong-bao-telegram.md``.

Mọi tin sinh ra từ **sổ lệnh**, nên giá, phí, lãi lỗ là số của sàn. Mã tin theo từng việc trong sổ:
khởi động lại không gửi lại. Lệnh tập chỉ có một tin lúc đóng, không chuông.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from crypto_trading.common.enums import Side
from crypto_trading.contracts.demo_profile import DemoProfile
from crypto_trading.contracts.execution import Step, TradeEvent
from crypto_trading.contracts.risk_ledger import RiskBudget
from crypto_trading.execution.auto import net
from crypto_trading.execution.bot import by_rule, summary
from crypto_trading.execution.desk import Held
from crypto_trading.execution.trade import Trade
from crypto_trading.notify import texts
from crypto_trading.notify.incident import FINE, Rule, Seen
from crypto_trading.notify.notice import BOT_DRILL, Notice, notice_id
from crypto_trading.risk import policy
from crypto_trading.storage.execution import ExecutionStore
from crypto_trading.storage.notices import Once
from crypto_trading.strategy import day_range, drill, reversal, rotation

BOT = "BOT_TRADE"
BLIND = "BOT_BLIND"
#: Không đọc được sàn demo lúc đang giữ lệnh quá chừng này thì báo.
BLIND_AFTER = timedelta(minutes=2)
BOT_RULES = {BLIND: Rule(2, good=3)}
#: Việc cũ hơn chừng này (Telegram tắt lâu, mới bật lần đầu) thì không báo nữa.
OLD = timedelta(hours=12)
#: Lệnh vừa vào: đợi sàn cho biết giá khớp, giá thanh lý tối đa chừng này.
WAIT = timedelta(seconds=40)

WHY = {
    "EXEC_STOP_HIT": "chạm SL", "EXEC_STOP_PASSED": "giá đã qua mức SL",
    "EXEC_BY_HAND": "bạn đóng trên trang demo", "EXEC_TIME_UP": "hết giờ giữ",
    "EXEC_AT_MIDDLE": "giá đã về đường trung bình",
    "EXEC_HALT": "bạn bấm Dừng khẩn", "EXEC_NO_STOP": "không đặt được SL",
    "EXEC_STOP_LOST": "mất SL trên sàn",
    "EXEC_STOP_STUCK": "SL đã chạm mà sàn chưa đóng, bot tự đóng",
    "EXEC_LATE_ENTRY": "lệnh tới sàn quá trễ", "EXEC_LIQUIDATED": "bị sàn thanh lý",
    "EXEC_FOREIGN": "trên tài khoản có vị thế lạ",
    "EXEC_UNEXPLAINED": "lệnh biến mất trên sàn, không có lần khớp nào",
}
#: Hết giờ giữ: mỗi luật một giờ khác nhau.
TIME_UP = {drill.DRILL: "hết 30 phút giữ", reversal.STRATEGY: "đã giữ đủ 5 ngày",
           day_range.STRATEGY: "tới 7 giờ sáng, luật này không giữ qua ngày"}


@dataclass(frozen=True)
class BotSources:
    store: ExecutionStore
    shown: Callable[[], dict[str, Held]]
    profile: Callable[[], DemoProfile | None]
    budget: Callable[[], RiskBudget | None]
    #: (đang giữ lệnh, lần đọc sàn trọn vẹn gần nhất).
    reading: Callable[[], tuple[bool, datetime | None]]


def _what(side: Side, symbol: str) -> str:
    """``SHORT ETH``: phần của tiêu đề, để đọc thông báo trên điện thoại là biết ngay chiều."""
    return f"{texts.SIDE[side]} {texts.coin(symbol)}"


def _moved_by(entry: Decimal, out: Decimal) -> str:
    """Giá đi bao nhiêu từ lúc vào tới lúc ra; không phải lãi lỗ."""
    if out == entry or entry <= 0:
        return ""
    way = "tăng" if out > entry else "giảm"
    return f" ({way} {texts.percent(abs(out - entry) / entry * 100, 2)})"


def _at_stop(side: Side, entry: Decimal, stop: Decimal, qty: Decimal) -> Decimal:
    """Lãi lỗ dự tính nếu chạm SL, đã trừ phí hai đầu và trượt giá dự phòng."""
    c = policy.COSTS
    out = stop * (1 - side.sign * c.stop_slippage)
    return qty * (side.sign * (out - entry) - c.taker_fee * (entry + out))


class BotTrades:
    def __init__(self, src: BotSources, once: Once, env: str) -> None:
        self._src, self._once, self._env = src, once, env

    def due(self, now: datetime) -> list[Notice]:
        out: list[Notice] = []
        for events in self._src.store.history():
            for i, e in enumerate(events):
                if now - e.at <= OLD and (n := self._notice(events[:i + 1], e, events, now)):
                    out.append(n)
        new = self._once.new([n.notice_id for n in out])
        out = [n for n in out if n.notice_id in new]
        self._once.done(new)
        return out

    def _notice(self, upto: Sequence[TradeEvent], e: TradeEvent, every: Sequence[TradeEvent],
                now: datetime) -> Notice | None:
        t = Trade.replay(list(upto))
        tiny = t.plan.source == drill.DRILL
        made: tuple[str, str, list[str]] | None = None
        first_live = e.step is Step.STOP_LIVE and sum(x.step is Step.STOP_LIVE for x in upto) == 1
        if e.step is Step.CLOSED:
            made = self._closed(upto, e, tiny)
        elif tiny:
            return None
        elif first_live:
            seen = self._src.shown().get(t.plan.symbol)
            if (seen is None or seen.entry is None or seen.at < e.at) and now - e.at < WAIT \
                    and every[-1] is e:
                return None  # nhịp đọc sàn kế tiếp mới có giá khớp
            made = self._opened(t, seen, now)
        elif e.step is Step.STOP_LIVE and t.moves:
            made = self._moved(upto, t)
        if made is None:
            return None
        mark, title, lines = made
        # Không gửi tin cũ dồn lại lúc Telegram vừa có mạng: quá nửa ngày thì bỏ.
        kind = BOT_DRILL if tiny else BOT
        return Notice(notice_id(BOT, "", e.event_id), kind, e.at,
                      texts.message(mark, title, self._env, e.at, lines), expires_at=e.at + OLD)

    def _opened(self, t: Trade, seen: Held | None,
                now: datetime) -> tuple[str, str, list[str]]:
        p, qty = t.plan, t.filled or t.plan.qty
        entry = seen.entry if seen is not None else None
        lines = [f"📌 {texts.SIDE_FULL[p.side]} {p.symbol}, đòn bẩy x{p.leverage}",
                 f"💵 Giá vào: {texts.price(entry) if entry else 'sàn chưa cho biết'}",
                 f"🛑 SL: {texts.price(t.stop)}, đã đặt trên sàn"]
        if entry:
            lines.append("📉 Nếu chạm SL: khoảng "
                         f"{texts.result(_at_stop(p.side, entry, t.stop, qty))}")
        lines += ["", f"📦 Khối lượng: {texts.number(qty)} {texts.coin(p.symbol)}"
                  + (f" ({texts.money(entry * qty)} USDT)" if entry else "")]
        if seen is not None and seen.margin:
            lines.append(f"💰 Ký quỹ (margin): {texts.money(seen.margin)} USDT")
        if seen is not None and seen.liquidation:
            lines.append(f"💥 Giá thanh lý: {texts.price(seen.liquidation)}")
        lines.append(f"📐 Luật: {texts.RULE.get(p.source, p.source)}")
        if p.exit_at is not None:
            lines.append(f"⏰ Chậm nhất {texts.clock(p.exit_at, now)} thì bot tự đóng")
        # Màu theo chiều lệnh, như trên app Binance; không phải lãi hay lỗ.
        mark = "🟢" if p.side is Side.LONG else "🔴"
        return mark, f"{_what(p.side, p.symbol)} · ĐÃ VÀO LỆNH", lines

    def _moved(self, upto: Sequence[TradeEvent], t: Trade) -> tuple[str, str, list[str]] | None:
        """Tin lúc **thấy** SL mới trên sàn; SL đặt lại ở mức cũ thì không phải là dời."""
        sent = {e.n: e.price for e in upto if e.step is Step.STOP_SEND}
        lives = [sent.get(e.n) for e in upto if e.step is Step.STOP_LIVE]
        old, new = lives[-2], lives[-1]
        if old is None or new is None or old == new:
            return None
        lines = [f"🛑 SL: {texts.price(old)} → {texts.price(new)}"]
        seen = self._src.shown().get(t.plan.symbol)
        if seen is not None and seen.entry is not None and t.filled is not None:
            got = _at_stop(t.plan.side, seen.entry, new, t.filled)
            lines.append(f"Nếu chạm SL mới: khoảng {texts.result(got)}.")
        return "🔁", f"{_what(t.plan.side, t.plan.symbol)} · ĐÃ DỜI SL", lines

    def _closed(self, upto: Sequence[TradeEvent], e: TradeEvent,
                tiny: bool) -> tuple[str, str, list[str]]:
        s, got = summary(upto), net(e)
        mark, much = "⚠️", "CHƯA RÕ LÃI LỖ"
        if got is not None:
            mark, much = "❌" if got < 0 else "✅", texts.result(got).upper()
        title = f"{much} · {_what(s.side, s.symbol)} · ĐÃ ĐÓNG LỆNH" + (" TẬP" if tiny else "")
        lines = [f"📌 {texts.SIDE_FULL[s.side]} {s.symbol}, giữ {texts.span(e.at - s.sent_at)}"]
        if not tiny:
            lines.append(f"📐 Luật: {texts.RULE.get(s.source, s.source)}")
        if e.entry is not None and e.price is not None:
            lines.append(f"💵 Giá vào {texts.price(e.entry)} → giá ra {texts.price(e.price)}"
                         + _moved_by(e.entry, e.price))
        if got is not None:
            lines.append(f"💰 Sau phí {texts.money(e.fee)} USDT"
                         + (f" và funding {texts.signed(e.funding)} USDT" if e.funding else "")
                         + f": {texts.result(got)}" + ("" if tiny else self._share(got)))
        why = WHY.get(e.reason, "chưa rõ")
        if s.stop != s.first_stop and e.reason == "EXEC_STOP_HIT":
            why = "chạm SL đã dời"
        elif e.reason == "EXEC_TIME_UP":
            why = TIME_UP.get(s.source, why)
        lines.append(f"Lý do đóng: {why}.")
        return mark, title, lines

    def _share(self, got: Decimal) -> str:
        p = self._src.profile()
        return f" ({texts.number((got / p.paper_capital * 100).quantize(Decimal('0.01')))} % vốn " \
               "bạn nhập)" if p is not None else ""

    def blind(self, now: datetime) -> dict[str, Seen]:
        holding, at = self._src.reading()
        if not holding or at is None or now - at < BLIND_AFTER:
            return {BLIND: FINE}
        return {BLIND: Seen(True, (
            f"Bot đang giữ một lệnh tiền giả nhưng không đọc được sàn demo từ "
            f"{texts.clock(at, now)}.", "SL đã đặt vẫn nằm trên sàn."))}

    def lines(self, now: datetime) -> list[str]:
        """Phần trong tin 07:00."""
        done = [summary(e) for e in self._src.store.history() if e[-1].step is Step.CLOSED]
        day = [t for t in done if now - t.closed_at <= timedelta(days=1)]
        drills = sum(t.source == drill.DRILL for t in done)
        known = [t.result for t in day if t.result is not None]
        out = ["🧪 Bot tiền giả: " + ("24 giờ qua không đóng lệnh nào." if not day else
               f"đóng {len(day)} lệnh, {texts.result(sum(known, Decimal(0)))}"
               + ("." if len(known) == len(day) else
                  f", chưa tính {len(day) - len(known)} lệnh thiếu số."))]
        if drills < drill.NEEDED:
            out.append(f"🧪 Lệnh tập: {drills}/{drill.NEEDED}.")
        else:
            until = rotation.ends(now)
            out.append(f"🧪 Luật tuần này: {texts.RULE[rotation.turn(now)]}. Từ "
                       f"{texts.clock(until, now)}: {texts.RULE[rotation.turn(until)]}.")
        ran = [f"{texts.RULE[r.source]} {r.closed} lệnh, "
               + (texts.result(r.result) if r.unknown < r.closed else "chưa rõ lãi lỗ")
               for r in by_rule(done) if r.closed and r.source != drill.DRILL]
        if ran:
            out.append(f"🧪 Từ đầu tới nay: {'; '.join(ran)}.")
        b = self._src.budget()
        if b is not None:
            out.append(f"🧪 Tiền giả còn được lỗ hôm nay: {texts.ratio(b.day.left)} USDT, "
                       f"tuần này: {texts.ratio(b.week.left)} USDT.")
        return out
