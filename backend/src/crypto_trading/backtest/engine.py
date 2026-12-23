"""Chạy đề xuất lệnh trên nến 1 phút (BTE-02). Quy ước: ``docs/thiet-ke/13-kiem-chien-luoc.md``.

Mọi quyết định tại phút ``m`` chỉ dùng phút **trước** ``m``; khớp ở giá mở của phút ``m`` cộng trượt
giá bất lợi. Trong một phút vừa chạm SL vừa có giá tốt thì luôn coi là chạm SL.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from crypto_trading.backtest.data import H4, MISSING, TRADED, Minutes, minute_of, time_of
from crypto_trading.common.enums import Side
from crypto_trading.contracts.candle import Candle
from crypto_trading.contracts.strategy import TradeProposal
from crypto_trading.ingestion.volatility import BAR, COUNT, HOLD, THRESHOLDS, Bar, last_burst
from crypto_trading.risk.sizing import Costs, stop_on_tick
from crypto_trading.safety.entry_gate import FUNDING_LIMIT

#: Bot biết nến H4 và đặt xong SL mới sau giờ đóng chừng này phút (đo thật: 27–46 giây).
KNOWN_AFTER = 1
#: BTC và ETH thu funding mỗi 8 giờ; số cũ hơn chừng này phút là đã thiếu một kỳ.
FUNDING_EVERY = 480
#: Hai cặp cùng có tín hiệu ở một nến → chọn cặp đứng trước (DEC-42).
PREFER = ("ETHUSDT", "BTCUSDT")
Trail = Callable[[Side, Decimal, Sequence[Candle]], Decimal]
_BAR = BAR // (time_of(1) - time_of(0))


@dataclass(frozen=True)
class Market:
    minutes: Minutes
    bars: list[Candle]
    funding: list[tuple[int, float]]
    tick: Decimal


@dataclass(frozen=True)
class Trade:
    """Mọi số tiền tính cho **một coin**."""
    symbol: str
    side: Side
    signal: int  # phút nến tín hiệu đóng
    entry: int
    exit: int  # phút khớp lệnh ra; lệnh còn sống tới trong phút này
    price: float  # giá biết được lúc quyết định, dùng để tính khối lượng
    stop: Decimal  # SL ban đầu, đã đúng bước giá
    entry_raw: float
    exit_raw: float
    entry_fill: float
    exit_fill: float
    fees: float
    funding: float  # dương = phải trả
    reason: str  # STOP | GAP | END
    trailed: bool  # SL lúc ra đã dời so với ban đầu
    closes: tuple[float, ...]  # giá đóng các nến H4 trong lúc giữ

    @property
    def risk(self) -> float:
        """1 R: khoảng giá từ lúc quyết định tới SL ban đầu."""
        return abs(self.price - float(self.stop))

    @property
    def net(self) -> float:
        return self.side.sign * (self.exit_fill - self.entry_fill) - self.fees - self.funding

    @property
    def r(self) -> float:
        return self.net / self.risk

    @property
    def gross_r(self) -> float:
        return self.side.sign * (self.exit_raw - self.entry_raw) / self.risk


@dataclass(frozen=True)
class Run:
    trades: list[Trade]
    #: Vì sao một tín hiệu không thành lệnh → số lần.
    skipped: Counter[str]
    #: Lý do phải chờ ở phút đầu tiên → số lần, kể cả khi sau đó vào được.
    waited: Counter[str]


class Engine:
    def __init__(self, markets: Mapping[str, Market], costs: Costs, trail: Trail, *,
                 gates: bool = True, worst_fill: bool = False) -> None:
        self._markets, self._trail, self._gates = markets, trail, gates
        self._worst = worst_fill
        self._in, self._out = float(costs.entry_slippage), float(costs.stop_slippage)
        self._fee = float(costs.taker_fee)
        self._closed = {s: {minute_of(c.close_time): i for i, c in enumerate(m.bars)}
                        for s, m in markets.items()}
        self._due = {s: [t for t, _ in m.funding] for s, m in markets.items()}

    # --- vào lệnh ----------------------------------------------------------------------------

    def _refusal(self, p: TradeProposal, minute: int) -> str | None:
        k, m = self._markets[p.symbol], self._markets[p.symbol].minutes
        i = minute - m.start
        # Phút trước hoặc phút này không có giao dịch: coi như giá đứng (``PRICE_STALE``).
        if not 0 < i < len(m.state) or m.state[i - 1] != TRADED or m.state[i] != TRADED:
            return "PRICE_STALE"
        bad = p.entry_problem(Decimal(repr(m.close[i - 1])), time_of(minute))
        if bad is not None:
            return bad.value
        if not self._gates:
            return None
        j = bisect_right(self._due[p.symbol], minute) - 1
        if j < 0 or minute - k.funding[j][0] >= FUNDING_EVERY:
            return "FUNDING_UNKNOWN"
        if abs(k.funding[j][1]) >= float(FUNDING_LIMIT):
            return "FUNDING_HIGH"
        return self._volatility(m, minute)

    @staticmethod
    def _volatility(m: Minutes, minute: int) -> str | None:
        """Như ``VolatilityFeed.read``: nến 5 phút gồm cả nến đang chạy, tới hết phút trước."""
        first, bars = minute // _BAR * _BAR - (COUNT - 1) * _BAR, []
        for a in range(first, minute, _BAR):
            i, j = a - m.start, min(a + _BAR, minute) - m.start
            if i < 0 or not any(m.state[i:j]):
                return "VOLATILITY_UNKNOWN"
            bars.append(Bar(time_of(a), Decimal(repr(max(m.high[i:j]))),
                            Decimal(repr(min(m.low[i:j])))))
        burst = last_burst(bars, THRESHOLDS[m.symbol])
        return "VOLATILITY" if burst is not None and time_of(minute) < burst + HOLD else None

    def enter(self, p: TradeProposal) -> tuple[int | None, str | None]:
        """``(phút vào, lý do chờ ở phút đầu)``. Không vào được → ``(None, lý do)``."""
        first = None
        for minute in range(minute_of(p.bar_close) + KNOWN_AFTER, minute_of(p.expires_at)):
            why = self._refusal(p, minute)
            if why is None:
                return minute, first
            first = first or why
        return None, first

    # --- giữ và ra ---------------------------------------------------------------------------

    def _hit(self, m: Minutes, long: bool, level: float, a: int, b: int) -> int | None:
        """Phút đầu tiên trong ``[a, b)`` chạm SL."""
        i, j = a - m.start, b - m.start
        if i >= j or (min(m.low[i:j]) > level if long else max(m.high[i:j]) < level):
            return None
        side = m.low if long else m.high
        return a + next(k for k, x in enumerate(side[i:j]) if (x <= level if long else x >= level))

    def follow(self, p: TradeProposal, entry: int) -> Trade:
        """Từ lúc khớp vào ở phút ``entry`` tới lúc ra."""
        k = self._markets[p.symbol]
        m, long, s = k.minutes, p.side is Side.LONG, p.side.sign
        first = stop = stop_on_tick(p.side, p.stop, k.tick)
        a, close, closes, reason = entry, minute_of(p.bar_close) + H4, [], "END"
        while True:
            # Nến H4 đóng lúc ``close``; SL mới có hiệu lực sau đó ``KNOWN_AFTER`` phút.
            b = min(close + KNOWN_AFTER, m.end)
            out = self._hit(m, long, float(stop), a, b)
            if out is not None:
                opened, level = m.open[out - m.start], float(stop)
                raw = min(level, opened) if long else max(level, opened)
                reason = "GAP" if raw != level else "STOP"
                if self._worst:
                    raw = (m.low if long else m.high)[out - m.start]
                break
            if b == m.end:
                out, raw = m.end - 1, m.last_price(m.end)
                break
            i = self._closed[p.symbol].get(close)
            if i is not None:
                closes.append(float(k.bars[i].close))
                stop = stop_on_tick(p.side, self._trail(p.side, stop, k.bars[max(0, i - 99):i + 1]),
                                    k.tick)
            a, close = b, close + H4
        price, entry_raw = m.close[entry - 1 - m.start], m.open[entry - m.start]
        fill_in, fill_out = entry_raw * (1 + s * self._in), raw * (1 - s * self._out)
        due = self._due[p.symbol]
        paid = sum(s * rate * (m.open[t - m.start] if m.state[t - m.start] != MISSING
                               else m.last_price(t))
                   for t, rate in k.funding[bisect_right(due, entry):bisect_right(due, out)])
        return Trade(p.symbol, p.side, minute_of(p.bar_close), entry, out, price, first, entry_raw,
                     raw, fill_in, fill_out, self._fee * (fill_in + fill_out), paid, reason,
                     stop != first, tuple(closes))

    # --- cả đoạn -----------------------------------------------------------------------------

    def run(self, proposals: Sequence[TradeProposal],
            outcome: Callable[[TradeProposal], Trade | str] | None = None) -> Run:
        """Một lệnh một lúc cho mọi cặp (DEC-42). Tín hiệu tới lúc đang có lệnh thì bỏ hẳn."""
        at: dict[int, dict[str, TradeProposal]] = {}
        for p in proposals:
            at.setdefault(minute_of(p.bar_close), {})[p.symbol] = p
        run, last = Run([], Counter(), Counter()), -1
        for t in sorted(at):
            here = at[t]
            if last >= t + KNOWN_AFTER:  # lúc bot biết nến này thì lệnh cũ vẫn chưa ra
                run.skipped["IN_POSITION"] += len(here)
                continue
            run.skipped["OTHER_PAIR"] += len(here) - 1
            p = next(here[s] for s in PREFER if s in here)
            got = outcome(p) if outcome else self.outcome(p, run.waited)
            if isinstance(got, str):
                run.skipped[got] += 1
                continue
            run.trades.append(got)
            last = got.exit
        return run

    def outcome(self, p: TradeProposal, waited: Counter[str] | None = None) -> Trade | str:
        entry, why = self.enter(p)
        if why is not None and waited is not None:
            waited[why] += 1
        return self.follow(p, entry) if entry is not None else why or "EXPIRED"
