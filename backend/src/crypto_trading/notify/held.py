"""Canh lệnh người dùng đang mở (MAN-04). Thiết kế: ``docs/thiet-ke/25-canh-lenh-dang-mo.md``.

Chỉ nhìn số ``AccountFeed`` đã đọc rồi nói có gì xấu; đếm, nhắc lại và gửi do ``AlertWatcher`` lo.
Tin chỉ nêu sự việc: không khuyên đóng hay giữ, không nêu hướng. Không đọc được tài khoản thì mọi
sự cố giữ nguyên, không bao giờ coi là đã hết.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import ROUND_FLOOR, Decimal

from crypto_trading.account.books import LedgerView
from crypto_trading.account.feed import AccountStatus, AccountView
from crypto_trading.account.parse import Funding
from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.contracts.account import (
    AccountPosition,
    AccountSnapshot,
    ExitKind,
    ExitNote,
    Protection,
)
from crypto_trading.contracts.account_ledger import LossBook, LossPeriod
from crypto_trading.contracts.risk_profile import RiskSettings
from crypto_trading.notify import texts
from crypto_trading.notify.incident import FINE, UNKNOWN, WHOLE, Rule, Seen
from crypto_trading.risk.open_risk import (
    liquidation_too_close,
    open_risk,
    position_loss,
    stop_and_liquidation,
)
from crypto_trading.risk.policy import COSTS, MAX_OPEN_RISK_PERCENT, NEAR_LOSS_PERCENT
from crypto_trading.risk.sizing import LIQUIDATION_BUFFER
from crypto_trading.safety.entry_gate import FUNDING_LIMIT

log = logging.getLogger("crypto_trading.alerts")

_MIN = timedelta(minutes=1)
#: DEC-75. Ban đêm các lần nhắc lại không chuông, như DEC-56.
REPEAT = 15 * _MIN
#: DEC-75: vào lệnh xong có chừng này để đặt SL. Lệnh đang có SL đủ mà mất thì đợi ngắn hơn, chỉ để
#: người dùng kịp sửa SL (sàn hủy lệnh cũ rồi mới đặt lệnh mới).
SETTLE, EDITING = _MIN, timedelta(seconds=30)
#: Quá chừng này chưa đọc được tài khoản thì ``AccountFeed`` thôi trả số, rồi đếm thêm 1 phút.
_READS_LOST = 6
_HOLD = 2  # hai lần đọc khác nhau cùng thấy
#: Lịch sử lãi lỗ hỏng chừng này thì báo; ngắn hơn thì số lỗ chỉ chậm vài phút.
NO_LEDGER = 15 * _MIN
#: Đang báo gần chạm mức: phải xuống dưới chừng này phần trăm của mức mới tính là hết.
NEAR_AGAIN = NEAR_LOSS_PERCENT - 10

#: Đếm theo **lần đọc** tài khoản (khoảng 10 giây), trừ hai loại ``ACCOUNT_`` đếm theo nhịp.
HELD_RULES: Mapping[str, Rule] = {
    "NO_STOP": Rule(_HOLD, good=2, urgent=True, relapse_good=2, repeat=REPEAT),
    "NEAR_LIQ": Rule(good=6, urgent=True, relapse_good=30, repeat=REPEAT),
    "HELD_GONE": Rule(good=6, urgent=True, relapse_good=6),
    "LIQ_CLOSE": Rule(_HOLD, good=2, relapse_good=6),
    "OPEN_RISK": Rule(_HOLD, good=2, relapse_good=6),
    "CROSS": Rule(_HOLD, good=2, relapse_good=6),
    "HEDGE": Rule(_HOLD, good=2, relapse_good=6),
    "MULTI": Rule(_HOLD, good=2, relapse_good=6),
    "FUNDING": Rule(good=6, relapse_good=12),  # đếm theo lần hỏi funding, 5 phút một lần
    # MAN-05.
    "LOSS_DAY": Rule(good=2, urgent=True, relapse_good=2, repeat=REPEAT),
    "LOSS_WEEK": Rule(good=2, urgent=True, relapse_good=2, repeat=REPEAT),
    "NEAR_DAY": Rule(_HOLD, good=2, relapse_good=30),
    "NEAR_WEEK": Rule(_HOLD, good=2, relapse_good=30),
    "NO_LEDGER": Rule(_HOLD, good=6, relapse_good=30),
    "ACCOUNT_BLIND": Rule(_READS_LOST, good=6, urgent=True, relapse_good=30, repeat=REPEAT),
    "ACCOUNT_IDLE": Rule(15 * 6, good=6, relapse_good=30),
}
#: ``notices.kind`` dài tối đa 32.
_KEY_ROOM = 17
PLACE = {BinanceEnv.MAINNET: "ACCOUNT_MAINNET", BinanceEnv.TESTNET: "ACCOUNT_TESTNET"}
_ENV_MARK = {BinanceEnv.MAINNET: "M", BinanceEnv.TESTNET: "T"}
_CLOSED = ("Sàn không còn lệnh này nên các cảnh báo về nó đã hết.",
           "Đóng vì chốt lời, cắt lỗ hay bị thanh lý: xem lịch sử lệnh trên Binance.")
#: Hết vì không còn lệnh nào, không phải vì đã trong mức.
_EMPTY = Seen(False, ("Sàn không còn lệnh nào đang mở nên cảnh báo này đã hết.",),
              ended="KHÔNG CÒN LỆNH NÀO ĐANG MỞ", group=WHOLE)


@dataclass(frozen=True)
class HeldSources:
    view: Callable[[], AccountView]
    env: BinanceEnv
    #: Năm số của tiền thật; ``None`` = chưa nhập.
    profile: Callable[[], RiskSettings | None]
    #: (có biết không, giờ sàn gỡ cặp).
    ends_at: Callable[[str], tuple[bool, datetime | None]]
    #: Funding dự kiến và lúc hỏi; ``None`` = chưa hỏi được, hoặc số đã cũ.
    funding: Callable[[str], tuple[Funding | None, datetime] | None]
    #: Sổ lãi lỗ ngày, tuần (MAN-05).
    ledger: Callable[[], LedgerView]


def key(kind: str, env: BinanceEnv, symbol: str = "", side: Side | None = None) -> str:
    if len(symbol) > _KEY_ROOM:
        symbol = hashlib.sha256(symbol.encode()).hexdigest()[:_KEY_ROOM]
    return f"{kind}:{_ENV_MARK[env]}" + (f"|{symbol}" if symbol else "") \
        + (f"|{side.value[0]}" if side is not None else "")


def is_held(incident: str) -> bool:
    return incident.partition(":")[0] in HELD_RULES


def label(p: AccountPosition) -> str:
    return f"{texts.coin(p.symbol)} ({texts.SIDE[p.side]})"


class Held:
    def __init__(self, src: HeldSources) -> None:
        self._src = src
        self._last: AccountSnapshot | None = None
        self._profile: RiskSettings | None = None
        self._profile_error = self._ledger_error = False
        #: Ngày, tuần nào đã chạm mức: không báo hết trước khi kỳ đó qua (DEC-61).
        self._reached: dict[str, datetime] = {}
        #: Lệnh nào từng có SL che hết, trong lúc luồng này chạy.
        self._had_stop: set[tuple[str, Side]] = set()

    # --- dùng ở chỗ khác -------------------------------------------------------------------------

    def mine(self, incident: str) -> bool:
        """Sự cố này của tài khoản đang xem."""
        return incident.partition(":")[2][:1] == _ENV_MARK[self._src.env]

    def summary(self) -> str | None:
        """Một dòng về các lệnh đang giữ; ``None`` = không giữ lệnh nào."""
        a = self._src.view().account
        if a is None:
            return "Chưa đọc được tài khoản nên không biết bạn có đang giữ lệnh không."
        if not a.positions:
            return None
        lack = {Protection.NONE: ", không có SL", Protection.PARTIAL: ", SL không che hết"}
        names = [f"{texts.coin(p.symbol)} ({texts.SIDE[p.side]}{lack.get(p.protection, '')})"
                 for p in a.positions]
        test = " trên tài khoản thử" if a.env is BinanceEnv.TESTNET else ""
        return f"📌 Bạn đang giữ{test}: {', '.join(names)}."

    # --- một nhịp --------------------------------------------------------------------------------

    def look(self, now: datetime, known: Iterable[str], *, warm: bool) -> dict[str, Seen]:
        """``known``: các sự cố đang theo dõi, để báo hết khi lệnh đã đóng. ``warm``: vừa bật hoặc
        máy vừa ngủ dậy, chưa kịp đọc."""
        view = self._src.view()
        a = view.account
        out = self._readable(view, now, warm)
        if a is None:
            return self._stamp(out, None)
        self._last = a
        equity = self._equity(a)
        mine: dict[str, Seen] = {}
        for p in a.positions:
            mine |= self._position(p, a, equity, now)
        mine |= self._whole(a, equity) | self._losses(self._ledger(), a, now)
        self._had_stop = {(p.symbol, p.side) for p in a.positions if (p.symbol, p.side)
                          in self._had_stop or p.protection is Protection.FULL}
        closed = {k: Seen(False, _CLOSED, ended="LỆNH ĐÃ ĐÓNG", group=k.partition(":")[2])
                  for k in known if is_held(k) and self.mine(k) and "|" in k and k not in mine}
        # Lệnh đã đóng xét trước: tin của nó nói rõ cặp nào, tin chung cho cả tài khoản thì thôi.
        return self._stamp(out, None) | self._stamp(closed | mine, a.read_at)

    def _stamp(self, found: Mapping[str, Seen], at: datetime | None) -> dict[str, Seen]:
        place = PLACE[self._src.env]
        return {k: replace(s, place=place, stamp=s.stamp if s.stamp is not None else at)
                for k, s in found.items()}

    def _equity(self, a: AccountSnapshot) -> Decimal:
        """DEC-60: số nhỏ hơn giữa vốn người dùng nhập và số dư ví. Không đọc được năm số (DB hỏng)
        thì dùng số cũ: mất DB không được làm mất cảnh báo thiếu SL."""
        try:
            self._profile, self._profile_error = self._src.profile(), False
        except Exception as e:  # noqa: BLE001
            if not self._profile_error:
                log.warning("không đọc được năm số", extra={"error_type": type(e).__name__})
            self._profile_error = True
        return a.wallet if self._profile is None else min(a.wallet, self._profile.paper_capital)

    def _open_limit(self) -> Decimal:
        """Các lệnh đang mở được lỗ tối đa bao nhiêu phần trăm vốn. Chưa nhập thì theo DEC-36."""
        return self._profile.open_risk_percent if self._profile is not None \
            else MAX_OPEN_RISK_PERCENT

    def _ledger(self) -> LedgerView:
        """Tính sổ hỏng không được làm mất cảnh báo thiếu SL."""
        try:
            got, self._ledger_error = self._src.ledger(), False
            return got
        except Exception as e:  # noqa: BLE001
            if not self._ledger_error:
                log.error("không tính được sổ lãi lỗ", extra={"error_type": type(e).__name__})
            self._ledger_error = True
            return LedgerView(status=AccountStatus.UNREADABLE)

    # --- có đọc được tài khoản không -------------------------------------------------------------

    def _readable(self, view: AccountView, now: datetime, warm: bool) -> dict[str, Seen]:
        blind, idle = (key(k, self._src.env) for k in ("ACCOUNT_BLIND", "ACCOUNT_IDLE"))
        if view.account is not None:
            held = ", ".join(label(p) for p in view.account.positions)
            line = (f"Đang giữ: {held}." if held else "Không có lệnh nào đang mở.",)
            return {blind: Seen(False, line), idle: Seen(False, line)}
        if warm:
            return {}
        why = [texts.KEY_REASON.get(r, "Quyền của khóa chưa đúng.") for r in view.key_reasons] \
            if view.status is AccountStatus.KEY_UNSAFE else \
            [texts.READ_PROBLEM[view.problem.value]] if view.problem is not None else []
        if self._last is None:
            return {blind: Seen(True, (
                *why, "Từ lúc app bật lên bot chưa đọc được lần nào, nên không biết bạn có đang "
                "giữ lệnh không.", texts.LOOK_YOURSELF), repeat=False)}
        at = texts.clock(self._last.read_at, now)
        if not self._last.positions:
            return {blind: UNKNOWN, idle: Seen(True, (
                *why, f"Lần cuối đọc được lúc {at}, lúc đó không có lệnh nào đang mở.",
                "Nếu bạn vào lệnh lúc này thì bot không canh được."))}
        held = ", ".join(label(p) for p in self._last.positions)
        return {blind: Seen(True, (
            *why, f"Lần cuối đọc được lúc {at}, lúc đó đang giữ: {held}.",
            "Lúc này bot không biết SL còn hay mất.", texts.LOOK_YOURSELF)), idle: UNKNOWN}

    # --- từng lệnh --------------------------------------------------------------------------------

    def _position(self, p: AccountPosition, a: AccountSnapshot, equity: Decimal,
                  now: datetime) -> dict[str, Seen]:
        env, s = self._src.env, p.side
        stop, near = self._stop(p, a, equity), self._near(p, a, equity)
        if near.bad:  # tin sát thanh lý đã nói luôn lệnh có SL hay không: nhắc lại một tin là đủ
            stop = replace(stop, repeat=False)
        return {
            key("NO_STOP", env, p.symbol, s): stop, key("NEAR_LIQ", env, p.symbol, s): near,
            key("LIQ_CLOSE", env, p.symbol, s): self._close(p),
            key("FUNDING", env, p.symbol, s): self._funding(p),
            key("HELD_GONE", env, p.symbol, s): self._gone(p, now)}

    def _lose(self, p: AccountPosition, loss: Decimal | None, equity: Decimal, when: str) -> str:
        if loss is None:
            return f"Ký quỹ bằng {p.margin_asset}, bot không tính được có thể mất bao nhiêu."
        text = f"{when} thì mất khoảng {texts.money(loss)} USDT"
        if equity <= 0:
            return text + "."
        share, limit = loss / equity * 100, self._open_limit()
        over = f" (mức của bạn là {texts.number(limit)} %)" if share > limit else ""
        return f"{text}, {texts.share(share)} vốn{over}."

    def _stop(self, p: AccountPosition, a: AccountSnapshot, equity: Decimal) -> Seen:
        stops = sorted((e for e in p.exits if e.counted), key=lambda e: e.trigger)
        at = ", ".join(texts.price(e.trigger) for e in stops)
        if p.protection is Protection.FULL:
            weak = ("SL là lệnh giới hạn: giá chạy quá nhanh thì có thể không khớp.",) \
                if any(ExitNote.MAY_NOT_FILL in e.notes for e in stops) else ()
            return Seen(False, (f"SL ở {at}, che hết {texts.number(p.qty)} "
                                f"{texts.coin(p.symbol)}.", *weak), label(p))
        coin = texts.coin(p.symbol)
        lines = [f"Giá vào {texts.price(p.entry)}, giá hiện tại {texts.price(p.mark)}."]
        if p.protection is Protection.PARTIAL:
            lines.append(f"SL ở {at} chỉ che {texts.number(p.covered)} trên {texts.number(p.qty)} "
                         f"{coin}. Còn {texts.number(p.qty - p.covered)} {coin} không có SL.")
        else:
            lines.append("Trên sàn không có SL nào che được lệnh này.")
        late = [e for e in p.exits if ExitNote.AFTER_LIQUIDATION in e.notes and e.trigger]
        if late:
            lines.append(f"SL ở {', '.join(texts.price(e.trigger) for e in late)} nằm sau giá "
                         "thanh lý: lệnh bị thanh lý trước khi SL kịp chạy.")
        gains = [e.trigger for e in p.exits if e.kind is ExitKind.TAKE_PROFIT and e.trigger]
        if gains:
            lines.append(f"Có chốt lời ở {', '.join(texts.price(g) for g in gains)}, nhưng đó "
                         "không phải SL.")
        if any(e.kind is ExitKind.TRAILING for e in p.exits):
            lines.append("Có lệnh chặn lỗ chạy theo giá (trailing). Bot chưa chắc nó đã chạy nên "
                         "không tính là SL.")
        lines.append(f"Giá thanh lý: {texts.price(p.liquidation)}." if p.liquidation is not None
                     else "Sàn chưa cho biết giá thanh lý.")
        lines += [self._lose(p, position_loss(p, a.wallet, COSTS), equity,
                             "Giá đi ngược tới cùng"), texts.NO_HAND]
        return Seen(True, tuple(lines), label(p), level=2 if p.protection is Protection.NONE else 1,
                    hold=EDITING if (p.symbol, p.side) in self._had_stop else SETTLE)

    def _near(self, p: AccountPosition, a: AccountSnapshot, equity: Decimal) -> Seen:
        """Đã đi 2/3 quãng đường từ giá vào tới giá thanh lý (DEC-75); còn cách một nửa trở lên mới
        tính là hết."""
        if p.liquidation is None:
            return UNKNOWN
        sign = p.side.sign
        left = sign * (p.mark - p.liquidation)
        whole = sign * (p.entry - p.liquidation)
        if whole <= 0:  # giá thanh lý đã qua giá vào: lấy quãng đường lúc mới mở lệnh
            whole = p.entry / p.leverage
        here = f"Giá hiện tại {texts.price(p.mark)}, giá thanh lý {texts.price(p.liquidation)}."
        if 3 * left > whole:
            return Seen(False, (here,), label(p)) if 2 * left >= whole else UNKNOWN
        gone = min(max(1 - left / whole, Decimal(0)), Decimal(1)) * 100
        stop = {Protection.FULL: "Lệnh có SL che hết, SL chưa tới giá kích hoạt.",
                Protection.PARTIAL: "SL trên sàn không che hết lệnh.",
                Protection.NONE: "Lệnh không có SL."}[p.protection]
        loss = None if p.margin_asset != "USDT" else p.margin if p.isolated \
            else max(a.wallet, Decimal(0))
        return Seen(True, (
            here, f"Đã đi {texts.number(gone.quantize(Decimal(1), ROUND_FLOOR))} % quãng đường từ "
            f"giá vào tới giá thanh lý. Giá chạy thêm {texts.percent(max(left, 0) / p.mark * 100)} "
            "nữa là bị thanh lý.", stop, self._lose(p, loss, equity, "Bị thanh lý")), label(p),
            level=2 if 10 * left <= whole else 1)

    def _close(self, p: AccountPosition) -> Seen:
        """Giá thanh lý phải xa hơn SL ít nhất ``LIQUIDATION_BUFFER`` lần, đo từ giá vào."""
        sign, far = p.side.sign, stop_and_liquidation(p)
        if far is None:
            return UNKNOWN  # thiếu SL đã có tin riêng
        stop, liquidation = far
        if not liquidation_too_close(stop, liquidation):
            return Seen(False, about=label(p))
        return Seen(True, (
            f"Giá vào {texts.price(p.entry)}, SL {texts.price(p.entry - sign * stop)}, giá thanh "
            f"lý {texts.price(p.liquidation)}.",
            f"Giá thanh lý chỉ xa bằng {texts.ratio(liquidation / stop)} lần SL. Luật của bạn là "
            f"ít nhất {texts.number(LIQUIDATION_BUFFER)} lần.",
            "Giá nhảy qua SL thì lệnh có thể bị thanh lý."), label(p), hold=SETTLE)

    def _funding(self, p: AccountPosition) -> Seen:
        got = self._src.funding(p.symbol)
        if got is None:
            return UNKNOWN
        funding, at = got
        if funding is None or p.side.sign * funding.rate < FUNDING_LIMIT:
            return Seen(False, about=label(p), stamp=at)
        cost = p.notional * abs(funding.rate)
        unit = "USDT" if p.margin_asset == "USDT" else p.margin_asset
        return Seen(True, (
            f"Bạn là bên trả: {texts.percent(abs(funding.rate) * 100, 3)} giá trị lệnh, khoảng "
            f"{texts.money(cost)} {unit} mỗi kỳ.",
            f"Kỳ tới lúc {texts.clock(funding.due_at, at)}. Đây là mức dự kiến, còn có thể đổi."),
            label(p), stamp=at)

    def _gone(self, p: AccountPosition, now: datetime) -> Seen:
        known, at = self._src.ends_at(p.symbol)
        if not known:
            return UNKNOWN
        if at is None:
            return Seen(False, ("Sàn đã bỏ lịch gỡ cặp này.",), label(p))
        left = at - now
        when = f"còn {texts.span(left)}" if left > timedelta(0) else "đã tới giờ"
        return Seen(True, (
            f"Binance sẽ gỡ {texts.coin(p.symbol)} lúc {texts.clock(at, now)}, {when}.",
            "Tới giờ đó sàn tự đóng lệnh còn mở. Những giờ cuối giá có thể chạy rất mạnh."),
            label(p), level=1 + (left <= timedelta(hours=24)) + (left <= timedelta(hours=1)))

    # --- cả tài khoản -----------------------------------------------------------------------------

    def _whole(self, a: AccountSnapshot, equity: Decimal) -> dict[str, Seen]:
        env = self._src.env
        cross = [p for p in a.positions if not p.isolated]

        def mode(on: bool, *lines: str) -> Seen:
            """Đang bật mà không giữ lệnh thì chưa đáng báo, nhưng cũng chưa phải đã tắt."""
            return FINE if not on else Seen(True, lines) if a.positions else UNKNOWN
        return {
            key("OPEN_RISK", env): self._risk(a, equity),
            key("CROSS", env): Seen(True, (
                f"Đang dùng ký quỹ chung (cross): {', '.join(label(p) for p in cross)}.",
                "Lệnh lỗ nặng thì sàn lấy cả số dư ví Futures để bù, không chỉ phần ký quỹ của "
                "lệnh đó.")) if cross else FINE if a.positions else _EMPTY,
            key("HEDGE", env): mode(
                a.hedge_mode, "Tài khoản đang bật chế độ hai chiều (hedge).",
                "Một cặp có thể vừa mua vừa bán cùng lúc, mỗi chiều cần SL riêng."),
            key("MULTI", env): mode(
                a.multi_assets, "Tài khoản đang bật nhiều loại tài sản ký quỹ (Multi-Assets).",
                "Lệnh lỗ có thể trừ vào cả các tài sản khác trong ví Futures.")}

    def _risk(self, a: AccountSnapshot, equity: Decimal) -> Seen:
        """DEC-36, DEC-76. Lệnh thiếu SL đã có tin riêng nêu số, nên phải có ít nhất một lệnh đủ SL
        góp vào thì mới báo ở đây."""
        if not a.positions:
            return _EMPTY
        r = open_risk(a, COSTS)
        if equity <= 0:
            return UNKNOWN
        share = r.total / equity * 100
        limit = self._open_limit()
        if share <= limit:
            return UNKNOWN if r.partial else Seen(False, (
                f"Các lệnh đang mở có thể mất tối đa khoảng {texts.money(r.total)} USDT, "
                f"{texts.share(share)} vốn.",))
        if r.protected <= 0:
            return UNKNOWN
        parts = [f"• {label(p)}: khoảng {texts.money(x)} USDT"
                 + ("" if p.protection is Protection.FULL else ", thiếu SL") + "."
                 for p, x in sorted(r.parts, key=lambda y: -y[1]) if x > 0]
        rest = [f"• và {len(parts) - 8} lệnh nữa."] if len(parts) > 8 else []
        some = ["Còn lệnh ký quỹ bằng tiền khác USDT, bot chưa tính vào."] if r.partial else []
        return Seen(True, (
            f"Mọi lệnh cùng đi ngược thì mất khoảng {texts.money(r.total)} USDT, "
            f"{texts.share(share)} vốn. Mức của bạn là {texts.number(limit)} %.",
            *parts[:8], *rest, *some), hold=SETTLE,
            level=1 + (share > 2 * limit) + (share > 4 * limit))

    # --- lỗ ngày, lỗ tuần (MAN-05) ----------------------------------------------------------------

    def _losses(self, view: LedgerView, a: AccountSnapshot, now: datetime) -> dict[str, Seen]:
        env, b = self._src.env, view.book
        if b is None or b.unexplained:
            why = [f"Số dư đổi thêm {texts.signed(b.unexplained)} USDT mà lịch sử của Binance chưa "
                   "có dòng nào giải thích."] if b is not None else \
                [texts.HISTORY_PROBLEM[view.problem.value]] if view.problem is not None else []
            blind = Seen(True, (
                *why, "Bot vẫn thấy lệnh và SL của bạn, nhưng chưa chắc biết hôm nay và tuần này "
                "đã lỗ bao nhiêu.", "👉 Tự xem lãi lỗ trên app Binance."), hold=NO_LEDGER)
        else:
            blind = FINE
        out = {key("NO_LEDGER", env): blind}
        if b is None:
            return out
        for kind, x, name, over in (("DAY", b.day, "Hôm nay", "Ngày mới"),
                                    ("WEEK", b.week, "Tuần này", "Tuần mới")):
            hit = self._hit(x, b, a, name, over, now)
            near = UNKNOWN if hit.bad else self._near_limit(x, b, name)
            # Sổ còn thiếu thì chỉ được báo xấu, không được báo là đã ổn.
            out |= {key(f"{k}_{kind}", env): replace(s, group=f"loss-{kind}") if s.bad or b.complete
                    else UNKNOWN for k, s in (("LOSS", hit), ("NEAR", near))}
        return out

    def _hit(self, x: LossPeriod, b: LossBook, a: AccountSnapshot, name: str, over: str,
             now: datetime) -> Seen:
        """Lỗ **đã chốt** tới mức. Đã chạm thì giữ tới hết kỳ, kể cả sau đó có lãi (DEC-61)."""
        if x.hit:
            self._reached[name] = x.start
        elif self._reached.get(name) == x.start:
            return UNKNOWN  # phí bằng BNB quy theo giá đang chạy nên số lỗ có thể lùi lại một chút
        else:
            return Seen(False, (self._so_far(x, name),))
        lines = [f"{name} đã lỗ {self._lost(-x.worst, x)}. Mức của bạn là "
                 f"{texts.number(x.percent)} %, tức {texts.money(x.limit)} USDT."]
        if x.realized > x.worst:
            lines.append(f"Đó là lúc lỗ nhiều nhất. Giờ còn {texts.result(x.realized)}, nhưng mức "
                         "đã chạm thì tính tới hết kỳ.")
        if x.fees < 0:
            lines.append(f"Trong đó phí giao dịch {texts.money(-x.fees)} USDT.")
        if a.positions:
            some = "ít nhất " if b.open_risk_partial else ""
            lines.append(f"Đang giữ: {', '.join(label(p) for p in a.positions)}. Các lệnh này còn "
                         f"có thể mất {some}khoảng {texts.money(b.open_risk)} USDT.")
        lines += [f"{over} bắt đầu lúc {texts.clock(x.until, now)}. Theo luật bạn đặt ra thì không "
                  "vào lệnh mới trước lúc đó.", "Bot không khóa được tài khoản của bạn."]
        # Không còn lệnh nào thì không lỗ thêm được: báo một lần là đủ, không nhắc.
        return Seen(True, tuple(lines), repeat=bool(a.positions),
                    level=1 + (-2 * x.worst >= 3 * x.limit) + (-x.worst >= 2 * x.limit))

    def _near_limit(self, x: LossPeriod, b: LossBook, name: str) -> Seen:
        """DEC-75: đã dùng 80 % mức, tính cả lỗ đang treo."""
        if x.limit <= 0:
            return UNKNOWN
        share = x.used / x.limit * 100
        if share < NEAR_LOSS_PERCENT:
            return Seen(False, (self._so_far(x, name),)) if share < NEAR_AGAIN else UNKNOWN
        settled = f"{name} {texts.result(x.realized)}"
        lines = [f"{settled}, các lệnh đang mở treo lỗ {texts.money(-b.floating)} USDT."
                 if b.floating < 0 else f"{settled}.",
                 f"Cộng lại là {texts.share(share)} của mức lỗ {texts.number(x.percent)} % "
                 f"({texts.money(x.limit)} USDT)."]
        lines.append(f"Còn {texts.number(round_down_cent(x.left))} USDT là chạm mức." if x.left > 0
                     else "Các lệnh đang treo lỗ mà đóng ở giá này là chạm mức.")
        return Seen(True, tuple(lines), level=1 + (share >= 100))

    @staticmethod
    def _lost(amount: Decimal, x: LossPeriod) -> str:
        money = f"{texts.money(amount)} USDT"
        return f"{money}, {texts.share(amount / x.base * 100)} vốn" if x.base > 0 else money

    @staticmethod
    def _so_far(x: LossPeriod, name: str) -> str:
        return f"{name} {texts.result(x.realized)}. Mức lỗ là {texts.money(x.limit)} USDT."


def round_down_cent(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), ROUND_FLOOR)
