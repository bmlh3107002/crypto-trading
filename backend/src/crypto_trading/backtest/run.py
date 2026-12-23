"""``ct-backtest``: kiểm chiến lược v1 theo DEC-44 (BTE-04). Quy ước đã chốt trước khi tải dữ liệu:
``docs/thiet-ke/13-kiem-chien-luoc.md``.

Chạy chính thức cần code đã commit (``--draft`` để bỏ qua, chỉ dùng với dữ liệu giả) và không ghi đè
kết quả cũ.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from random import Random
from statistics import fmean
from typing import Any

from crypto_trading.backtest.data import (
    MINUTE,
    MISSING,
    QUIET,
    DataError,
    covers,
    h4_candles,
    load_funding,
    load_minutes,
    minute_of,
    time_of,
)
from crypto_trading.backtest.engine import (
    FUNDING_EVERY,
    KNOWN_AFTER,
    Engine,
    Market,
    Run,
    Trade,
    Trail,
)
from crypto_trading.backtest.stats import RISK_LEVELS, equity, summary, verdict
from crypto_trading.common.enums import Side, SourceStatus
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.candle import Candle
from crypto_trading.contracts.strategy import StrategyResult, TradeProposal, proposal_id
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk import policy
from crypto_trading.strategy.breakout import (
    DRIFT_ATR,
    ENTRY_BARS,
    EXIT_BARS,
    STOP_ATR,
    VALID_FOR,
    WINDOW,
    evaluate,
    trail,
)

SYMBOLS = ("BTCUSDT", "ETHUSDT")
#: Mốc chia đoạn theo giờ vào lệnh (DEC-44).
B_FROM = minute_of(datetime(2022, 1, 1, tzinfo=UTC))
C_FROM = minute_of(datetime(2024, 12, 1, tzinfo=UTC))
#: (kênh vào, kênh ra, số ATR của SL). Chỉ để báo cáo, **không** dùng để chọn số.
VARIANTS = ((10, 5, "2"), (55, 20, "2"), (20, 10, "1.5"), (20, 10, "3"))
RANDOM_RUNS, RANDOM_SEED = 300, 20261223
#: Sau giờ công bố chừng này phút thì coi là SL khớp vì tin.
NEWS_MINUTES = 15


def _rules(symbol: str, tick: str, lo: str, hi: str, market_max: str, most: str,
           notional: str) -> SymbolRules:
    d = Decimal
    return SymbolRules(
        symbol=symbol, status="TRADING", contract_type="PERPETUAL", margin_asset="USDT",
        delivery_at=datetime(2100, 12, 25, 8, tzinfo=UTC), tick_size=d(tick), min_price=d(lo),
        max_price=d(hi), step_size=d("0.001"), min_qty=d("0.001"), max_qty=d(most),
        market_step_size=d("0.001"), market_min_qty=d("0.001"), market_max_qty=d(market_max),
        min_notional=d(notional), percent_up=d("1.03"), percent_down=d("0.97"),
        trigger_protect=d("0.03"), market_take_bound=d("0.03"), liquidation_fee=d("0.0125"),
        max_orders=200, order_types=frozenset({"MARKET", "STOP_MARKET"}))


#: Bộ lọc của sàn thật đọc 2026-12-22; dùng cho cả đoạn vì không có bộ lọc cũ.
RULES = {"BTCUSDT": _rules("BTCUSDT", "0.10", "556.80", "4529764", "120", "1000", "50"),
         "ETHUSDT": _rules("ETHUSDT", "0.01", "39.86", "306177", "2000", "10000", "20")}


def segment(t: Trade) -> str:
    return "A" if t.entry < B_FROM else "B" if t.entry < C_FROM else "C"


def prepare(job: tuple[str, str]) -> tuple[Market, list[StrategyResult]]:
    """Đọc dữ liệu một cặp và xét **mọi** nến H4 bằng đúng hàm chiến lược đang chạy thật."""
    folder, symbol = Path(job[0]), job[1]
    prices, rates = (list(folder.glob(f"{symbol}-{k}-*.zip")) for k in ("1m", "fundingRate"))
    if covers(prices) != covers(rates):
        raise DataError(f"{symbol}: nến và funding không phủ cùng một đoạn")
    minutes, funding = load_minutes(prices, symbol), load_funding(rates, symbol)
    bars = h4_candles(minutes)
    results = [evaluate(bars[max(0, i + 1 - WINDOW):i + 1], symbol=symbol,
                        now=c.close_time + KNOWN_AFTER * MINUTE) for i, c in enumerate(bars)]
    return Market(minutes, bars, funding, RULES[symbol].tick_size), results


def trailing(bars: int) -> Trail:
    """Như ``breakout.trail`` nhưng với số nến khác; chỉ cho các bộ số lân cận."""
    def move(side: Side, stop: Decimal, rows: Sequence[Candle]) -> Decimal:
        last = rows[-bars:]
        if len(last) < bars or last[-1].open_time - last[0].open_time != \
                (bars - 1) * (last[0].close_time - last[0].open_time):
            return stop
        return max(stop, min(c.low for c in last)) if side is Side.LONG \
            else min(stop, max(c.high for c in last))
    return move


def propose(r: StrategyResult, side: Side, level: Decimal, name: str,
            stop_atr: Decimal = STOP_ATR) -> TradeProposal:
    assert r.close is not None and r.atr is not None
    return TradeProposal(
        proposal_id=proposal_id(name, r.symbol, r.as_of), strategy=name, symbol=r.symbol,
        side=side, bar_close=r.as_of, created_at=r.computed_at, expires_at=r.as_of + VALID_FOR,
        close=r.close, level=level, atr=r.atr, stop=r.close - side.sign * stop_atr * r.atr,
        max_drift=DRIFT_ATR * r.atr)


def channel(bars: list[Candle], results: list[StrategyResult], n: int,
            stop_atr: Decimal) -> list[TradeProposal]:
    """Đề xuất khi thay độ dài kênh giá và SL."""
    out = []
    for i, r in enumerate(results):
        if r.status is not SourceStatus.HEALTHY:
            continue
        before, close = bars[i - n:i], bars[i].close
        high, low = max(c.high for c in before), min(c.low for c in before)
        if close > high or close < low:
            side, level = (Side.LONG, high) if close > high else (Side.SHORT, low)
            out.append(propose(r, side, level, f"breakout-{n}-{stop_atr}", stop_atr))
    return out


def random_means(engine: Engine, results: Mapping[str, list[StrategyResult]],
                 runs: int = RANDOM_RUNS, seed: int = RANDOM_SEED) -> list[float]:
    """Vào lệnh ở nến ngẫu nhiên với cùng tần suất và cùng tỉ lệ mua / bán của từng cặp, cùng SL,
    cùng cách ra, cùng cổng chặn. Không kiểm "còn ngoài đỉnh / đáy" vì không có đỉnh / đáy nào."""
    rng, cache = Random(seed), {}
    usable = {s: [r for r in rows if r.status is SourceStatus.HEALTHY]
              for s, rows in results.items()}
    rate = {s: sum(r.signal is not None for r in rows) / max(1, len(rows))
            for s, rows in usable.items()}
    longs = {s: sum(r.signal is Side.LONG for r in rows) /
             max(1, sum(r.signal is not None for r in rows)) for s, rows in usable.items()}

    def outcome(p: TradeProposal) -> Trade | str:
        key = (p.symbol, p.side, p.bar_close)
        if key not in cache:
            cache[key] = engine.outcome(p)
        return cache[key]

    out = []
    for _ in range(runs):
        picks = []
        for s, rows in usable.items():
            for r in rows:
                if rng.random() < rate[s]:
                    side = Side.LONG if rng.random() < longs[s] else Side.SHORT
                    picks.append(propose(r, side, r.close - side.sign * r.atr, "random"))
        trades = engine.run(picks, outcome).trades
        if trades:
            out.append(fmean(t.r for t in trades))
    return sorted(out)


def _groups(trades: list[Trade], key: Callable[[Trade], str]) -> dict[str, Any]:
    names = sorted({key(t) for t in trades})
    return {k: summary([t for t in trades if key(t) == k]) for k in names}


def news_exits(trades: list[Trade], events: list[tuple[str, int]]) -> dict[str, Any]:
    """Lệnh ra vì SL trong ``NEWS_MINUTES`` phút sau giờ công bố."""
    near = [t for t in trades if t.reason != "END"
            and any(0 <= t.exit - m < NEWS_MINUTES for _, m in events)]
    return {"known_from": time_of(min(m for _, m in events)).isoformat(), "events": len(events),
            "exits": summary(near)} if events else {}


def analyse(markets: Mapping[str, Market], results: Mapping[str, list[StrategyResult]],
            events: list[tuple[str, int]], runs: int = RANDOM_RUNS) -> tuple[dict[str, Any], Run]:
    base = [r.proposal for rows in results.values() for r in rows if r.proposal is not None]
    costs = policy.COSTS
    twice = costs.model_copy(update={"entry_slippage": 2 * costs.entry_slippage,
                                     "stop_slippage": 2 * costs.stop_slippage})
    engine = Engine(markets, costs, trail)
    run = engine.run(base)
    doubled = Engine(markets, twice, trail).run(base).trades
    money = {str(p): asdict(equity(run.trades, p, rules=RULES, tables=WEB_TABLES))
             for p in RISK_LEVELS}
    ts = run.trades
    out = {
        "verdict": verdict(ts, doubled, segment, {k: v["drawdown"] for k, v in money.items()}),
        "signals": len(base), "skipped": dict(run.skipped), "waited": dict(run.waited),
        "all": summary(ts), "segments": _groups(ts, segment),
        "years": _groups(ts, lambda t: str(time_of(t.entry).year)),
        "symbols": _groups(ts, lambda t: t.symbol), "sides": _groups(ts, lambda t: t.side.value),
        "segment_sides": _groups(ts, lambda t: f"{segment(t)} {t.side.value}"),
        "exits": dict(Counter(t.reason for t in ts)),
        "costs_r": {"slippage": fmean(((t.entry_fill - t.entry_raw) + (t.exit_raw - t.exit_fill))
                                      * t.side.sign / t.risk for t in ts),
                    "fees": fmean(t.fees / t.risk for t in ts),
                    "funding": fmean(t.funding / t.risk for t in ts)} if ts else {},
        "equity": money, "news": news_exits(ts, events),
        # Từ đây trở xuống chỉ để đọc, không dùng để xét đạt hay chọn số.
        "report_only": {
            "no_gates": summary(Engine(markets, costs, trail, gates=False).run(base).trades),
            "worst_fill": summary(Engine(markets, costs, trail, worst_fill=True).run(base).trades),
            "variants": {f"{n}/{x} SL {k}": summary(Engine(markets, costs, trailing(x)).run(
                [p for s, m in markets.items()
                 for p in channel(m.bars, results[s], n, Decimal(k))]).trades)
                for n, x, k in ((ENTRY_BARS, EXIT_BARS, str(STOP_ATR)), *VARIANTS)}}}
    means = random_means(engine, results, runs)
    if means and ts:
        mine = fmean(t.r for t in ts)
        out["report_only"]["random"] = {
            "runs": len(means), "mean": fmean(means), "p05": means[int(len(means) * 0.05)],
            "p95": means[int(len(means) * 0.95)],
            "beaten": sum(x < mine for x in means) / len(means)}
    return out, run


def describe(m: Market) -> dict[str, Any]:
    st = m.minutes.state
    return {"from": time_of(m.minutes.start).isoformat(), "to": time_of(m.minutes.end).isoformat(),
            "minutes": len(st), "missing": st.count(MISSING), "no_trades": st.count(QUIET),
            "h4": len(m.bars), "funding": len(m.funding),
            "funding_gaps": sum(b[0] - a[0] != FUNDING_EVERY for a, b in
                                zip(m.funding, m.funding[1:], strict=False))}


def code_commit(draft: bool) -> str:
    here = Path(__file__).parent

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(here), *args], capture_output=True, text=True,
                              check=True).stdout.strip()
    if draft:
        return "draft"
    if git("status", "--porcelain", "--", str(here.parent)):
        raise SystemExit("code chưa commit: không chạy chính thức")
    return git("rev-parse", "HEAD")


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="ct-backtest", description=__doc__)
    a.add_argument("folder", type=Path)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--events", type=Path, help="JSON [[loại, giờ ISO]]: tin đã biết giờ công bố")
    a.add_argument("--draft", action="store_true")
    args = a.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"{args.out} đã có: không ghi đè kết quả cũ")
    commit = code_commit(args.draft)
    digest = hashlib.sha256()
    files = sorted(args.folder.glob("*.zip"))
    for f in files:
        digest.update(f.name.encode() + hashlib.sha256(f.read_bytes()).digest())
    with ProcessPoolExecutor(len(SYMBOLS)) as pool:
        got = dict(zip(SYMBOLS, pool.map(prepare, [(str(args.folder), s) for s in SYMBOLS]),
                       strict=True))
    markets, results = {s: g[0] for s, g in got.items()}, {s: g[1] for s, g in got.items()}
    events = [(k, minute_of(datetime.fromisoformat(t))) for k, t in
              json.loads(args.events.read_text())] if args.events else []
    out, run = analyse(markets, results, events)
    out = {"commit": commit, "files": len(files), "files_sha256": digest.hexdigest(),
           "data": {s: describe(m) for s, m in markets.items()}} | out
    out["trades"] = [asdict(t) | {"r": t.r, "gross_r": t.gross_r, "stop": str(t.stop)}
                     for t in run.trades]
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "trades"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
