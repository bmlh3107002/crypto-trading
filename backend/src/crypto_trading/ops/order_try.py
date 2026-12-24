"""``ct-order thu`` (EXE-02): thử tay gửi lệnh bằng **tiền giả** trên sàn demo.

Người dùng tự chạy, gõ ``CO`` rồi mới gửi. Hai vòng với khối lượng nhỏ nhất sàn cho phép: một vòng
mua (kèm các câu hỏi tài liệu Binance không trả lời), một vòng bán. Không cần backend, không cần DB.

An toàn: từ lúc gửi lệnh vào đầu tiên, mọi đường ra (xong, lỗi, Ctrl+C) đều qua ``flatten``: đóng
hết vị thế, hủy các SL đã gửi, đọc lại tới khi sàn trống. Không làm được thì nói rõ và thoát mã 3.

Khối lượng làm tròn **lên** vì đây là mức nhỏ nhất đủ điều kiện, không phải khối lượng tính theo rủi
ro (loại đó luôn làm tròn xuống).

Mã thoát: 0 xong hết · 1 dừng giữa chừng hoặc chưa gửi gì, sàn không còn lệnh · 2 thiếu khóa ·
3 **có thể còn vị thế, phải tự đóng trên trang demo**.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from typing import Any, TextIO

import httpx
from binance_gateway.client import BinanceReadClient
from binance_gateway.clock import ServerClock
from binance_gateway.errors import ClockNotSyncedError, GatewayError, IpBannedError
from binance_gateway.ratelimit import RateGuard
from binance_orders.client import DEMO_HOST, DemoOrderClient
from binance_orders.confirm import confirm
from binance_orders.errors import OrderRejectedError, OutcomeUnknownError
from binance_orders.models import OrderState, StopState

from crypto_trading.common.enums import Side
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.config.demo_trade import KEY_VAR, SECRET_VAR, DemoTradeSetup, load_demo_trade
from crypto_trading.contracts.symbol_rules import RulesError, SymbolRules, parse_rules
from crypto_trading.ops.account_check import plain
from crypto_trading.ops.logging import configure_logging
from crypto_trading.risk.sizing import stop_on_tick

SYMBOLS = ("ETHUSDT", "BTCUSDT")
LEVERAGE = 10
#: SL cách giá 2 %: đủ xa để không chạm trong vài giây thử, còn rất xa giá thanh lý của x10.
STOP_AWAY = Decimal("0.02")
#: Trên mức tối thiểu 10 % để giá nhích trong lúc gửi không làm lệnh thành quá nhỏ.
NOTIONAL_SPARE = Decimal("1.1")
STOP_DEADLINE = 5.0  # DEC-82
FLATTEN_SECONDS = 90.0
#: Hạn của lệnh (3 giây) cộng phần bù của ``confirm`` và 1 giây: sau đó lệnh chưa rõ không tới nữa.
LATE_ORDER = 6.0
ZERO_READS = 3
SETUP_TEXT = {
    DemoTradeSetup.NO_KEY: f"thiếu {KEY_VAR}",
    DemoTradeSetup.NO_SECRET: f"thiếu {SECRET_VAR}",
    DemoTradeSetup.BAD_KEY: f"{KEY_VAR} sai dạng (chỉ chữ và số)",
    DemoTradeSetup.BAD_SECRET: f"{SECRET_VAR} sai dạng (chỉ chữ và số)",
    DemoTradeSetup.SAME_VALUES: "khóa và secret trùng nhau, dán nhầm?",
    DemoTradeSetup.REAL_KEY: "khóa này đang dùng cho sàn thật, phải tạo khóa riêng trên sàn demo",
}


class StopTrialError(Exception):
    """Dừng thử; lời nhắn viết sẵn cho người dùng."""


def _dec(v: object) -> Decimal:
    if not isinstance(v, str):
        raise StopTrialError("Sàn trả số liệu lạ, dừng.")
    try:
        n = Decimal(v)
    except InvalidOperation:
        raise StopTrialError("Sàn trả số liệu lạ, dừng.") from None
    if not n.is_finite():
        raise StopTrialError("Sàn trả số liệu lạ, dừng.")
    return n


def smallest_qty(rules: SymbolRules, price: Decimal) -> Decimal:
    step = rules.market_step_size
    need = max(rules.market_min_qty, rules.min_notional * NOTIONAL_SPARE / price)
    return (need / step).to_integral_value(ROUND_CEILING) * step


class Trial:
    def __init__(self, keys: BinanceCredentials, symbol: str, out: TextIO, *,
                 transport: httpx.BaseTransport | None, clock: Clock,
                 mono: Callable[[], float], pause: Callable[[float], Any]) -> None:
        self.keys, self.symbol, self.out = keys, symbol, out
        self.mono, self.pause = mono, pause
        self.clock = ServerClock(clock)
        guard = RateGuard(clock)
        self.read = BinanceReadClient(f"https://{DEMO_HOST}", guard=guard, server_clock=self.clock,
                                      clock=clock, transport=transport)
        self.orders = DemoOrderClient(keys.api_key, keys.api_secret, guard=guard,
                                      server_clock=self.clock, transport=transport)
        self.rules: SymbolRules
        self.stamp = 0
        self.wallet = Decimal(0)
        self.stop_ids: list[str] = []
        self.closes = 0
        #: Trước lúc này, một lệnh chưa rõ kết quả vẫn có thể tới sàn: chưa được tin là sàn trống.
        self.quiet_until = 0.0
        self.answers: list[tuple[str, str]] = []

    def close(self) -> None:
        self.read.close()
        self.orders.close()

    def say(self, text: str) -> None:
        try:
            print(text, file=self.out, flush=True)
        except (OSError, ValueError):  # màn hình bị đóng: không được cản việc đóng vị thế
            pass

    def answer(self, question: str, text: str) -> None:
        self.answers.append((question, text))
        self.say(f"  → {question} {text}")

    def _id(self, name: str) -> str:
        return f"ctt-{self.stamp}-{name}"

    # --- đọc sàn --------------------------------------------------------------------------------

    def _keys(self) -> tuple[Any, Any]:
        return self.keys.api_key, self.keys.api_secret

    def position(self) -> Decimal:
        return sum((_dec(p.get("positionAmt")) for p in self.read.positions(*self._keys())
                    if isinstance(p, dict) and p.get("symbol") == self.symbol), Decimal(0))

    def mark(self) -> Decimal:
        price = _dec(self.read.premium_index(self.symbol).get("markPrice"))
        if price <= 0:
            raise StopTrialError("Sàn trả giá lạ, dừng.")
        return price

    def balance(self) -> Decimal:
        for a in self.read.account(*self._keys()).get("assets") or []:
            if isinstance(a, dict) and a.get("asset") == "USDT":
                return _dec(a.get("walletBalance"))
        raise StopTrialError("Không thấy số dư USDT trên tài khoản demo.")

    def _waiting(self) -> list[str]:
        return [str(o.get("clientAlgoId"))
                for o in self.read.open_algo_orders(self.symbol, *self._keys())
                if isinstance(o, dict) and o.get("algoStatus") == "NEW"]

    def waiting_stops(self) -> set[str]:
        return set(self._waiting())

    def count_stops(self) -> int:
        return len(self._waiting())

    # --- gửi ------------------------------------------------------------------------------------

    def settle[T: (OrderState, StopState)](
            self, send: Callable[[], T], find: Callable[[], T | None], *,
            give_up: float = 30.0) -> T | None:
        """Gửi một lần. Không biết kết quả thì hỏi lại; ``None`` = chắc chắn sàn không nhận."""
        try:
            return send()
        except OutcomeUnknownError as e:
            self.say(f"  Chưa biết sàn đã nhận chưa ({e.code}), đang hỏi lại theo mã lệnh...")
            return confirm(e, find, now_ms=self.clock.timestamp_ms, pause=self.pause,
                           give_up_ms=int(give_up * 1000))

    def market(self, side: Side, qty: Decimal, name: str, *, closing: bool) -> OrderState | None:
        cid, way = self._id(name), "BUY" if side is Side.LONG else "SELL"
        if not closing:
            self.quiet_until = self.mono() + LATE_ORDER
        return self.settle(
            lambda: self.orders.market(self.symbol, way, qty, cid, reduce_only=closing),
            lambda: self.orders.order(self.symbol, cid))

    def place_stop(self, side: Side, trigger: Decimal, name: str, *, qty: Decimal | None = None,
                   give_up: float = STOP_DEADLINE) -> StopState | None:
        """SL cho vị thế ``side``. Mã được nhớ trước khi gửi để lúc dọn không sót lệnh nào."""
        cid, way = self._id(name), "SELL" if side is Side.LONG else "BUY"
        if cid not in self.stop_ids:
            self.stop_ids.append(cid)
        return self.settle(lambda: self.orders.stop(self.symbol, way, trigger, cid, qty=qty),
                           lambda: self.orders.stop_state(cid), give_up=give_up)

    def trigger(self, side: Side, price: Decimal, away: Decimal = STOP_AWAY) -> Decimal:
        raw = price * (1 - away if side is Side.LONG else 1 + away)
        return stop_on_tick(side, raw, self.rules.tick_size)

    # --- trước khi gửi --------------------------------------------------------------------------

    def prepare(self) -> tuple[Decimal, Decimal]:
        self.read.sync_time()
        if self.clock.status() != "OK":
            raise StopTrialError(f"Đồng hồ máy lệch với sàn ({self.clock.status()}), chưa gửi gì.")
        self.stamp = self.clock.timestamp_ms()
        self.rules = parse_rules(self.read.exchange_info(), self.symbol)
        if self.rules.problem:
            raise StopTrialError(f"Sàn demo không cho giao dịch {self.symbol} "
                                 f"({self.rules.problem}).")
        conf = self.read.account_config(*self._keys())
        if conf.get("dualSidePosition") is not False \
                or conf.get("multiAssetsMargin") is not False:
            raise StopTrialError("Tài khoản demo đang bật hai chiều (Hedge) hoặc nhiều loại tài "
                                 "sản ký quỹ. Tắt trên trang demo rồi chạy lại.")
        if any(_dec(p.get("positionAmt")) != 0 for p in self.read.positions(*self._keys())):
            raise StopTrialError("Tài khoản demo đang có vị thế. Đóng trên trang demo rồi chạy "
                                 "lại.")
        for s in SYMBOLS:
            if self.read.open_orders(s, *self._keys()) \
                    or self.read.open_algo_orders(s, *self._keys()):
                raise StopTrialError(f"Tài khoản demo đang có lệnh chờ ở {s}. Hủy trên trang demo "
                                     "rồi chạy lại.")
        self.wallet = self.balance()
        price = self.mark()
        qty = smallest_qty(self.rules, price)
        if self.wallet < qty * price / LEVERAGE * 4:
            raise StopTrialError(f"Số dư demo {plain(self.wallet)} USDT không đủ để thử.")
        return qty, price

    def set_up_pair(self) -> None:
        for action in (lambda: self.orders.set_isolated(self.symbol),
                       lambda: self.orders.set_leverage(self.symbol, LEVERAGE)):
            try:
                action()
            except OutcomeUnknownError:
                pass  # đọc lại ngay dưới đây mới là kết luận
        rows = self.read.symbol_config(self.symbol, *self._keys())
        if len(rows) != 1 or rows[0].get("marginType") != "ISOLATED" \
                or rows[0].get("leverage") != LEVERAGE:
            raise StopTrialError("Không đặt được isolated và đòn bẩy, chưa vào lệnh.")
        self.say(f"  Đã đặt isolated, x{LEVERAGE}; đọc lại từ sàn thấy đúng.")

    # --- một vòng -------------------------------------------------------------------------------

    def enter(self, side: Side, qty: Decimal, n: int) -> tuple[Decimal, str, Decimal]:
        """Vào lệnh rồi đặt SL trong hạn. Trả khối lượng, mã SL, giá vào."""
        t0 = self.mono()
        got = self.market(side, qty, f"vao{n}", closing=False)
        filled_at = self.mono()
        if got is None or got.filled <= 0:
            raise StopTrialError("Sàn không nhận hoặc không khớp lệnh vào.")
        price = got.avg_price or self.mark()
        self.say(f"  Đã {'mua' if side is Side.LONG else 'bán'} {plain(got.filled)}, giá khớp "
                 f"{plain(got.avg_price)}, trạng thái {got.status} ({filled_at - t0:.2f} giây)")
        name = f"sl{n}"
        trigger = self.trigger(side, price)
        stop = self.place_stop(side, trigger, name)
        cid = self._id(name)
        while stop is not None and self.mono() - filled_at <= STOP_DEADLINE:
            if cid in self.waiting_stops():
                gap = stop.created_ms - got.updated_ms
                self.say(f"  SL {plain(trigger)} đã nằm trên sàn")
                self.answer(f"Vòng {n}: từ lúc khớp tới lúc có SL:",
                            f"{gap} mili giây theo giờ sàn; {self.mono() - filled_at:.2f} giây tới "
                            "lúc đọc lại thấy")
                return got.filled, cid, price
            self.pause(0.2)
        raise StopTrialError("Quá 5 giây không thấy SL trên sàn: đóng vị thế ngay (DEC-82).")

    def attempt(self, question: str, action: Callable[[], OrderState | StopState | None]) -> bool:
        """Một câu hỏi: sàn nhận hay từ chối, bằng mã nào. Không biết kết quả → ném lỗi, đi đóng."""
        try:
            got = action()
        except OrderRejectedError as e:
            self.answer(question, f"KHÔNG, sàn từ chối ({e.code}, mã {e.binance_code})")
            return False
        except OutcomeUnknownError:
            self.quiet_until = self.mono() + LATE_ORDER
            raise
        self.answer(question, "không rõ, sàn không ghi nhận lệnh" if got is None else "ĐƯỢC")
        return got is not None

    def drop_stop(self, name: str) -> None:
        if not self.orders.cancel_stop(self._id(name)):
            self.say(f"  Sàn nói không còn lệnh {name} để hủy.")

    def ask_before(self, price: Decimal) -> None:
        for what, find in (("lệnh thường", lambda: self.orders.order(self.symbol, self._id("0"))),
                           ("SL", lambda: self.orders.stop_state(self._id("0")))):
            question = f"Hỏi một {what} không có thì sàn nói:"
            try:
                got = find()
            except OrderRejectedError as e:
                self.answer(question, f"mã lạ {e.binance_code} ({e.code})")
            else:
                self.answer(question, "không có (-2013)" if got is None else "có?!")
        if self.attempt("Đặt SL trước khi có vị thế được không?", lambda: self.place_stop(
                Side.LONG, self.trigger(Side.LONG, price), "sltruoc")):
            self.drop_stop("sltruoc")

    def ask_holding(self, qty: Decimal, cid: str, price: Decimal) -> None:
        side, near = Side.LONG, self.trigger(Side.LONG, price)
        far = self.trigger(side, price, STOP_AWAY * Decimal("1.5"))
        # Hai câu "cùng mã" gửi thẳng, không qua ``settle``: hỏi lại theo mã sẽ thấy lệnh đầu.
        self.attempt("Gửi lại SL cùng mã được không?",
                     lambda: self.orders.stop(self.symbol, "SELL", near, cid))
        self.say(f"  Số SL đang chờ trên sàn: {self.count_stops()}")
        if self.attempt("Đặt SL đóng-hết mới khi SL cũ còn đó được không?",
                        lambda: self.place_stop(side, far, "slmoi")):
            self.drop_stop("slmoi")
        if self.attempt("Đặt thêm SL theo khối lượng khi SL đóng-hết còn đó được không?",
                        lambda: self.place_stop(side, far, "slluong", qty=qty)):
            self.drop_stop("slluong")
        self.attempt("Gửi lại lệnh vào đã khớp, cùng mã, sàn có nhận không?",
                     lambda: self.orders.market(self.symbol, "BUY", qty, self._id("vao1"),
                                                reduce_only=False))
        self.say(f"  Vị thế lúc này: {plain(self.position())} "
                 f"({plain(qty)} là một lệnh; gấp đôi nghĩa là sàn KHÔNG chống trùng)")
        if cid not in self.waiting_stops():
            raise StopTrialError("SL đầu tiên không còn trên sàn: đóng vị thế ngay.")

    def round(self, n: int, side: Side, qty: Decimal, *, questions: bool) -> None:
        self.say(f"\nVòng {n}: {'MUA' if side is Side.LONG else 'BÁN'} {self.symbol}")
        filled, cid, price = self.enter(side, qty, n)
        if questions:
            self.ask_holding(filled, cid, price)
        if not self.close_position():
            raise StopTrialError("Chưa đóng được vị thế.")
        self.say("  Đã đóng, đọc lại sàn không còn vị thế.")
        self.pause(2)
        left = cid in self.waiting_stops()
        self.answer(f"Vòng {n}: đóng vị thế rồi, SL có tự mất không?",
                    "KHÔNG, phải tự hủy" if left else "CÓ")
        if not self.clean_stops():
            raise StopTrialError("Chưa hủy được SL thừa.")

    # --- đóng, dọn ------------------------------------------------------------------------------

    def clean_stops(self) -> bool:
        """Hủy các SL do lần thử này gửi (không đụng lệnh khác). ``True`` = đọc lại không còn."""
        for _ in range(5):  # sàn có thể nhận hai SL cùng mã: mỗi lần hủy chỉ mất một
            mine = self.waiting_stops() & set(self.stop_ids)
            if not mine:
                return True
            for cid in mine:
                self.orders.cancel_stop(cid)
        return False

    def close_position(self) -> bool:
        """Đóng tới khi ``ZERO_READS`` lần đọc liền nhau đều là 0. SL giữ nguyên trong lúc đóng."""
        end, zeros, told, refused = self.mono() + FLATTEN_SECONDS, 0, "", 0
        while self.mono() < end:
            try:
                held = self.position()
                if held == 0:
                    zeros += self.mono() >= self.quiet_until
                    if zeros >= ZERO_READS:
                        return True
                else:
                    zeros = 0
                    self.closes += 1
                    self.market(Side.SHORT if held > 0 else Side.LONG, abs(held),
                                f"dong{self.closes}", closing=True)
            except IpBannedError:
                self.say("  Sàn cấm địa chỉ mạng này (418), không gửi được gì nữa.")
                return False
            except (GatewayError, StopTrialError) as e:
                zeros = 0
                code = e.code if isinstance(e, GatewayError) else "BAD_DATA"
                if code != told:
                    self.say(f"  Chưa đóng được ({code}), thử lại...")
                    told = code
                if isinstance(e, ClockNotSyncedError):
                    self._try(self.read.sync_time)
                if code == "REDUCE_ONLY_REJECTED":
                    refused += 1  # lần đầu có thể chỉ do vị thế vừa đóng mà sàn báo trễ
                    if refused > 1:  # sàn: "conflicts with existing open orders; cancel ..."
                        self._try(self.clean_stops)
            self.pause(0.5)
        return False

    @staticmethod
    def _try(action: Callable[[], Any]) -> bool:
        try:
            return bool(action())
        except GatewayError:
            return False

    def flatten(self) -> bool:
        if not self.close_position():
            return False
        for _ in range(20):
            if self._try(self.clean_stops):
                return True
            self.pause(0.5)
        return False

    # --- đối chiếu ------------------------------------------------------------------------------

    def reconcile(self) -> None:
        """Lãi lỗ tính lại từ từng lần khớp, so với số sàn ghi và với số dư ví."""
        rows: list[dict[str, Any]] = []
        for _ in range(10):
            rows = self.read.user_trades(self.symbol, *self._keys(), start_ms=self.stamp,
                                         end_ms=self.clock.timestamp_ms())
            net = sum((_dec(r["qty"]) * (1 if r["side"] == "BUY" else -1) for r in rows),
                      Decimal(0))
            if rows and net == 0:
                break
            self.pause(1)
        else:
            self.say("Chưa đối chiếu được: sàn chưa trả đủ các lần khớp.")
            return
        cash = sum((_dec(r["qty"]) * _dec(r["price"]) * (1 if r["side"] == "SELL" else -1)
                    for r in rows), Decimal(0))
        volume = sum((_dec(r["qty"]) * _dec(r["price"]) for r in rows), Decimal(0))
        pnl = sum((_dec(r["realizedPnl"]) for r in rows), Decimal(0))
        fee = sum((_dec(r["commission"]) for r in rows), Decimal(0))
        moved = self.balance() - self.wallet
        self.say("\nĐối chiếu (tiền giả):")
        self.say(f"  {len(rows)} lần khớp, tổng giá trị {volume:.2f} USDT")
        self.say(f"  Lãi lỗ bot tính {cash:.4f}, sàn ghi {pnl:.4f}")
        self.say(f"  Phí {fee:.4f} USDT ({fee / volume * 100:.4f} % giá trị)")
        self.say(f"  Số dư ví đổi {moved:.4f}, lãi lỗ trừ phí {pnl - fee:.4f}")
        if any(r.get("commissionAsset") != "USDT" for r in rows):
            self.say("  Có phí thu bằng đồng khác USDT nên không so được với số dư")
        ok = abs(cash - pnl) < Decimal("0.01") and abs(moved - (pnl - fee)) < Decimal("0.01")
        self.say("  KHỚP" if ok else "  LỆCH quá 0,01 USDT, cần xem lại")


def run_trial(env: Mapping[str, str], symbol: str, out: TextIO, *, ask: Callable[[str], str],
              transport: httpx.BaseTransport | None = None, clock: Clock = utcnow,
              mono: Callable[[], float] = time.monotonic,
              pause: Callable[[float], Any] = time.sleep) -> int:
    keys = load_demo_trade(env)
    if isinstance(keys, DemoTradeSetup):
        print(f"Chưa dùng được khóa: {SETUP_TEXT[keys]}.", file=out)
        return 2
    t = Trial(keys, symbol, out, transport=transport, clock=clock, mono=mono, pause=pause)
    try:
        t.say(f"Sàn: DEMO, tiền giả (https://{DEMO_HOST})")
        try:
            qty, price = t.prepare()
        except (GatewayError, StopTrialError, RulesError) as e:
            t.say(f"Chưa gửi gì. {_reason(e)}")
            return 1
        except Exception as e:  # noqa: BLE001 — sàn trả dạng lạ
            t.say(f"Chưa gửi gì. Lỗi trong code: {type(e).__name__}")
            return 1
        t.say(f"Số dư demo: {plain(t.wallet)} USDT. Giá {symbol}: {plain(price)}")
        t.say(f"Sẽ làm: 2 vòng {symbol}, mỗi lệnh {plain(qty)} (khoảng {qty * price:.0f} USDT, "
              f"x{LEVERAGE}), SL cách 2 %, rồi đóng hết. Mất khoảng 1 phút.")
        try:
            agreed = ask("Gõ CO rồi Enter để gửi lệnh tiền giả: ").strip().upper() == "CO"
        except (EOFError, KeyboardInterrupt):
            agreed = False
        if not agreed:
            t.say("Không gửi gì.")
            return 1
        return _send(t, qty, price)
    finally:
        t.close()


def _reason(e: Exception) -> str:
    return f"Sàn báo lỗi {e.code}." if isinstance(e, GatewayError) else str(e)


def _send(t: Trial, qty: Decimal, price: Decimal) -> int:
    done = False
    try:
        t.say("\nChuẩn bị:")
        t.set_up_pair()
        t.ask_before(price)
        t.round(1, Side.LONG, qty, questions=True)
        t.round(2, Side.SHORT, qty, questions=False)
        done = True
    except KeyboardInterrupt:
        t.say("\nĐã bấm dừng.")
    except (GatewayError, StopTrialError) as e:
        t.say(f"\nDỪNG: {_reason(e)}")
    except Exception as e:  # noqa: BLE001 — lỗi lạ cũng phải đi đóng vị thế trước đã
        t.say(f"\nDỪNG vì lỗi trong code: {type(e).__name__}")
    try:
        t.say("\nKiểm lại sàn, đóng và hủy nốt nếu còn. Đừng tắt cửa sổ này...")
        empty = t.flatten()
    except BaseException as e:  # noqa: BLE001 — kể cả Ctrl+C lần hai
        t.say(f"Bị ngắt lúc đang đóng ({type(e).__name__}).")
        empty = False
    if not empty:
        t.say(f"\n🚨 CÓ THỂ CÒN LỆNH {t.symbol} TRÊN SÀN DEMO. Vào trang demo, tự đóng vị thế và "
              "hủy lệnh chờ.")
        return 3
    t.say("Sàn demo không còn vị thế, không còn SL của lần thử này.")
    try:
        t.reconcile()
    except (GatewayError, StopTrialError) as e:
        t.say(f"Chưa đối chiếu được. {_reason(e)}")
        done = False
    except Exception as e:  # noqa: BLE001 — sàn trả dạng lạ
        t.say(f"Chưa đối chiếu được, lỗi trong code: {type(e).__name__}")
        done = False
    if t.answers:
        t.say("\nTóm tắt:")
        for question, text in t.answers:
            t.say(f"  {question} {text}")
    t.say("\nXONG." if done else "\nCHƯA XONG, nhưng sàn đã sạch.")
    return 0 if done else 1


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "thu" or len(args) > 2 or (len(args) == 2 and args[1] not in SYMBOLS):
        print("Cách dùng: ct-order thu [ETHUSDT|BTCUSDT]", file=sys.stderr)
        return 2
    configure_logging("WARNING", stream=sys.stderr)
    return run_trial(os.environ if env is None else env, args[1] if len(args) == 2 else SYMBOLS[0],
                     sys.stdout, ask=input)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
