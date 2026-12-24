"""EXE-08: bot tiền giả chạy ba luật luân phiên, từ nến tới lúc đóng lệnh. Nến, job, cổng duyệt, sổ
và lịch luân phiên đều là đồ thật; chỉ sàn demo là giả."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.exc import OperationalError

from crypto_trading.common.enums import SafetyState, Side, SourceStatus, Timeframe
from crypto_trading.config.demo_trade import DemoTradeSetup
from crypto_trading.contracts.decision import Outcome
from crypto_trading.execution.auto import order_plan
from crypto_trading.execution.keeper import Why
from crypto_trading.ingestion.candle_feed import MARKET_ENV
from crypto_trading.ingestion.candles import Series
from crypto_trading.orchestrator.approver import strategy_results
from crypto_trading.orchestrator.handlers import build_handlers
from crypto_trading.orchestrator.jobs import JobRow, JobRunner, JobState
from crypto_trading.orchestrator.replay import replay
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.strategy import drill, registry, rotation
from tests.bot_rig import BAR, BTC, ETH, H4, BotRig
from tests.demo_exchange import DemoExchange
from tests.keeper_rig import KEYS, LOST
from tests.test_alerts import cfg  # noqa: F401
from tests.test_approval import offer, result
from tests.test_bot_api import web

D = Decimal
HOUR = 3600
N = 500
MONDAY = datetime(2026, 12, 28, tzinfo=UTC)  # 7 giờ sáng thứ Hai, bắt đầu tuần của ``range-1``


class Chain(BotRig):
    """Bàn thử có thêm nến và bộ job thật."""

    def __init__(self, repo) -> None:
        super().__init__(repo)
        self.turn = rotation.turn
        self.save()

    def at(self, when: datetime) -> None:
        self.ex.t += (when - self.ex.clock()).total_seconds()

    def put(self, symbol: str, end: datetime, *bars: tuple[str, str, str], late: int = 40) -> None:
        """Các nến (đóng, cao, thấp) liền nhau, nến cuối đóng lúc ``end``; tới sau ``late`` giây."""
        if self.ex.clock() < end + timedelta(seconds=late):
            self.at(end + timedelta(seconds=late))
        raw = []
        for i, (c, h, lo) in enumerate(bars):
            t = int((end - (len(bars) - i) * H4).timestamp() * 1000)
            raw.append([t, c, h, lo, c, "9", t + 4 * 3_600_000 - 1, "9", 9, "1", "1", "0"])
        CandleStore(self.repo).ingest(Series(MARKET_ENV, symbol, Timeframe.H4), raw,
                                      server_time=self.ex.clock(), ingested_at=self.ex.clock(),
                                      backfill=len(bars) > 9)

    def past(self, end: datetime, level: str = "1700", *tail: tuple[str, str, str]) -> None:
        """500 nến của hai cặp, đi ngang quanh ``level`` rồi tới ``tail``; chưa có nến cuối."""
        for s, mid in ((BTC, D(47000)), (ETH, D(level))):
            flat = [(str(mid + i % 2), str(mid + 5), str(mid - 5)) for i in range(N)]
            self.put(s, end - H4, *flat[len(tail):], *(tail if s == ETH else flat[:len(tail)]))

    def btc(self, end: datetime, n: int = 1) -> None:
        """BTC đi ngang, không nến nào giống hệt nến trước."""
        hours = [int((end - (n - 1 - i) * H4).timestamp()) // 14400 for i in range(n)]
        self.put(BTC, end, *((str(47000 + h % 2), "47005", "46995") for h in hours))

    def judge(self) -> dict[str, object]:
        """Nến mới về: chạy job rồi đưa kết quả cho cổng duyệt."""
        now = self.ex.clock()
        events, jobs = EventLogStore(self.repo), JobLogStore(self.repo)
        runner = JobRunner(jobs, events, build_handlers(self.repo), clock=lambda: now)
        EventScanner(events, runner, clock=lambda: now).run_once()
        runner.run_once()
        assert runner.error is None
        self.results = [r for name in registry.RUNNING for r in strategy_results(jobs, name, now)]
        assert all(r.status is SourceStatus.HEALTHY for r in self.results), self.results
        return {(r.strategy, r.symbol): r for r in self.results}

    def new(self, end: datetime, eth: tuple[str, str, str]) -> dict[str, object]:
        self.btc(end)
        self.put(ETH, end, eth, late=41)
        return self.judge()

    @property
    def stop(self) -> Decimal:
        [sl] = [a for a in self.ex.algos if a["algoStatus"] == "NEW"]
        return D(sl["triggerPrice"])

    @property
    def last(self):
        return self.bot.view().history[0]


@pytest.fixture
def rig(pg_repo, monkeypatch) -> Chain:
    monkeypatch.setattr(drill, "NEEDED", 0)
    return Chain(pg_repo)


# Trước đó ETH quanh 1.700, mỗi nến cao thấp cách 10 → ATR = 10. Nến rớt: biên độ thật
# 1.701 − 1.540 = 161 → ATR = (13 × 10 + 161) / 14 = 20,7857. Mua ở 1.546,2 thì SL = 1.504,63.
DROP = ("1546.2", "1700", "1540")


def bought(rig: Chain) -> None:
    """Đang giữ lệnh mua ETH của ``reversal-1``, vào lúc 12 giờ UTC thứ Năm 24/12."""
    rig.past(BAR)
    rig.new(BAR, DROP)
    rig.ex.price[ETH] = D("1546.22")
    rig.run(12, approve=True)
    assert rig.held[ETH] > 0


def test_reversal_from_candles_to_the_middle(rig):
    rig.past(BAR)
    got = rig.new(BAR, DROP)
    # Cùng nến đó phá vỡ giá muốn BÁN: đúng chuyện đã đo ở thiết kế 32, tuần này không tới lượt.
    assert got["breakout-1", ETH].signal is Side.SHORT
    assert got["reversal-1", ETH].signal is Side.LONG and got["range-1", ETH].signal is Side.SHORT
    rig.ex.price[ETH] = D("1546.22")
    made = {d.proposal.strategy: d for d in rig.approver.run_once()}
    assert {made[x].reasons[0] for x in ("breakout-1", "range-1")} == {"NOT_TURN"}
    d = made["reversal-1"]
    assert d.outcome is Outcome.APPROVED and d.order.stop == D("1504.63")
    assert order_plan(d).exit_at == BAR + timedelta(days=5)
    start = rig.ex.wallet
    rig.run(12)
    assert rig.stop == D("1504.63") and rig.bot.view().trade.source == "reversal-1"
    rig.approver.run_once()  # ``breakout-1`` thêm một lý do: đang giữ lệnh
    assert rig.approver.run_once() == []  # sau đó không ghi thêm

    # Trung bình 20 nến khoảng 1.685: đóng ở 1.650 thì chưa thoát, và không dời SL.
    rig.ex.price[ETH] = D("1650")
    rig.new(BAR + H4, ("1650", "1655", "1546"))
    rig.run(60)
    assert rig.held[ETH] > 0 and rig.stop == D("1504.63")
    rig.ex.price[ETH] = D("1702")
    rig.new(BAR + 2 * H4, ("1702", "1705", "1650"))
    rig.run(20)
    assert rig.ex.flat and rig.last.reason == Why.AT_MIDDLE and rig.ex.worst_naked < 0.3
    assert rig.last.result == rig.ex.wallet - start > 0
    assert 0 <= rig.last.result - rig.book[-1].pnl < D("0.00000001")  # sổ rủi ro làm tròn xuống
    rules = {r.source: (r.closed, r.unknown, r.result) for r in rig.bot.view().rules}
    assert rules == {"drill-1": (0, 0, 0), "breakout-1": (0, 0, 0), "range-1": (0, 0, 0),
                     "reversal-1": (1, 0, rig.last.result)}


def test_new_jobs_replay_identically(rig):
    rig.past(BAR)
    rig.new(BAR, DROP)
    rep = replay(rig.repo, build_handlers(rig.repo), now=BAR + H4)
    assert rep.problems == [] and rep.jobs >= 6


def test_week_changes_while_a_trade_is_held(rig):
    """Lệnh đảo chiều mở thứ Năm, giữ qua thứ Hai. Tuần mới của ``range-1``: lệnh cũ theo luật cũ,
    tín hiệu mới không chen vào; máy sập đúng lúc đổi tuần. Hết 5 ngày thì đóng."""
    bought(rig)
    end, price = BAR, 1546
    while end < MONDAY:  # mỗi nến thấp hơn một chút nên không bao giờ về trung bình
        end, price = end + H4, price - 1
        rig.btc(end)
        rig.put(ETH, end, (str(price), str(price + 3), str(price - 3)), late=41)
        rig.run(5)
        assert rig.held[ETH] > 0, end
    [entry] = rig.entries
    rig.boot()
    rig.run(12, approve=True)
    assert rig.bot.view().turn.strategy == "range-1" and rig.bot.view().trade.source == "reversal-1"
    assert rig.stop == D("1504.63") and rig.entries == [entry]
    # Thứ Hai: nến khung rồi một nến phá khung.
    rig.new(MONDAY + H4, (str(price), str(price + 2), str(price - 2)))
    got = rig.new(MONDAY + 2 * H4, (str(price - 5), str(price), str(price - 6)))
    assert got["range-1", ETH].proposal is not None
    made = {d.proposal.strategy: d for d in rig.approver.run_once()}
    assert "TRADE_OPEN" in made["range-1"].reasons and "NOT_TURN" not in made["range-1"].reasons
    rig.run(12, approve=True)
    assert rig.entries == [entry] and rig.held[ETH] > 0
    rig.at(BAR + timedelta(days=5, seconds=-30))
    rig.run(20)
    assert rig.held[ETH] > 0
    rig.run(30)
    assert rig.ex.flat
    rig.run(60)
    assert rig.last.reason == Why.TIME_UP and rig.last.source == "reversal-1"


# Khung 0–4 giờ UTC thứ Hai: 1.500–1.540. Nến 8–12 giờ đóng ở 1.546,2: ngoài khung, SL ở 1.500.
BOX, INSIDE, OUT = ("1520", "1540", "1500"), ("1530", "1545", "1510"), ("1546.2", "1550", "1529")
OUT_AT = MONDAY + 3 * H4


def broke_out(rig: Chain) -> None:
    rig.past(OUT_AT, "1520", BOX, INSIDE)
    got = rig.new(OUT_AT, OUT)
    assert got["range-1", ETH].signal is Side.LONG
    rig.ex.price[ETH] = D("1546.22")
    rig.run(12, approve=True)
    assert rig.held[ETH] > 0


def test_range_trade_closes_at_seven_in_the_morning(rig):
    start = rig.ex.wallet
    broke_out(rig)
    t = rig.bot.view().trade
    assert (t.source, rig.stop) == ("range-1", 1500)
    assert t.exit_at == MONDAY + timedelta(days=1)
    rig.ex.price[ETH] = D("1560")
    for k in (4, 5):  # nến mới không dời SL, không làm thoát sớm
        rig.new(MONDAY + k * H4, (str(1560 + k), "1570", "1540"))
        rig.run(12, approve=True)
        assert rig.stop == 1500
    rig.at(MONDAY + timedelta(days=1, seconds=-20))
    rig.run(10)
    assert rig.held[ETH] > 0
    rig.run(25)
    assert rig.ex.flat and rig.ex.moves[-1][0] - rig.ex.t > -20  # đóng trong vài giây
    # 0 giờ UTC cũng là giờ thu funding: đợi sàn chốt phí rồi mới ghi sổ.
    rig.run(70)
    assert rig.last.reason == Why.TIME_UP and rig.last.source == "range-1"
    assert rig.last.result == rig.ex.wallet - start > 0
    assert 0 <= rig.last.result - rig.book[-1].pnl < D("0.00000001")  # sổ rủi ro làm tròn xuống


def test_no_network_at_the_exit_time(rig):
    """Mất mạng từ trước 7 giờ sáng: SL vẫn nằm trên sàn, có mạng lại là đóng ngay."""
    broke_out(rig)
    out = MONDAY + timedelta(days=1)
    rig.at(out - timedelta(minutes=1))

    def down(method, path, params):
        raise LOST
    rig.ex.on_call = down
    rig.run(8 * 60)
    assert rig.held[ETH] > 0 and rig.stop == 1500 and rig.bot.keeper.problem is not None
    rig.ex.on_call = None
    rig.run(30)
    assert rig.ex.flat and rig.last.reason == Why.TIME_UP


def test_machine_off_over_the_exit_time(rig):
    broke_out(rig)
    rig.at(MONDAY + timedelta(days=1, hours=3))
    rig.boot()
    rig.run(20)
    assert rig.ex.flat
    rig.run(70)
    assert rig.last.reason == Why.TIME_UP


def test_emergency_stop_and_pause(rig):
    """Tạm dừng vẫn thoát theo luật (DEC-83); chỉ không vào lệnh mới."""
    bought(rig)
    rig.safety.pause("USER_PAUSE", trigger_source="dashboard", actor="user")
    rig.ex.price[ETH] = D("1702")
    rig.new(BAR + H4, ("1702", "1705", "1546"))
    rig.run(20)
    assert rig.ex.flat and rig.last.reason == Why.AT_MIDDLE
    assert rig.safety.state is SafetyState.PAUSED


def test_middle_was_reached_while_the_machine_was_off(rig):
    """Nến giữa đã về trung bình, nến cuối lại rớt xuống: bật máy lên là đóng."""
    bought(rig)
    rig.ex.price[ETH] = D("1600")
    rig.btc(BAR + 3 * H4, 3)
    rig.put(ETH, BAR + 3 * H4, ("1650", "1655", "1546"), ("1702", "1705", "1650"),
            ("1600", "1702", "1595"))
    rig.boot()
    rig.run(20)
    assert rig.ex.flat
    rig.run(70)
    assert rig.last.reason == Why.AT_MIDDLE


def test_stop_and_middle_at_the_same_time(rig):
    """Sàn demo quét SL đúng lúc nến về trung bình: chỉ đóng một lần, sổ ghi đúng là chạm SL."""
    start = rig.ex.wallet
    bought(rig)
    orders = len(rig.ex.orders)
    rig.btc(BAR + H4)
    rig.put(ETH, BAR + H4, ("1702", "1705", "1546"), late=41)
    rig.ex.go(ETH, "1504")
    rig.run(30)
    assert rig.ex.flat and rig.last.reason == Why.STOP_HIT
    assert rig.last.result == rig.ex.wallet - start < 0
    assert len(rig.ex.orders) <= orders + 1
    assert len([e for e in rig.book if e.trade_id == rig.last.trade_id]) == 2


def test_no_network_when_the_middle_is_reached(rig):
    """Ý định đóng đã ghi sổ: có mạng lại là đóng, kể cả khi máy vừa tắt bật."""
    bought(rig)
    rig.new(BAR + H4, ("1702", "1705", "1546"))

    def no_orders(method, path, params):
        if method == "POST":
            raise LOST
    rig.ex.on_call = no_orders
    rig.run(60)
    assert rig.held[ETH] > 0 and rig.bot.keeper.trade.must_close == Why.AT_MIDDLE
    assert rig.stop == D("1504.63")
    rig.ex.on_call = None
    rig.boot()
    rig.run(30)
    assert rig.ex.flat and rig.last.reason == Why.AT_MIDDLE and rig.ex.worst_naked < 0.3


def test_db_down_while_looking_at_candles(rig, monkeypatch):
    """Không đọc được nến: SL giữ nguyên, có DB lại thì thoát ở nhịp kế."""
    bought(rig)
    rig.new(BAR + H4, ("1702", "1705", "1546"))
    read = CandleStore.read

    def broken(*a, **kw):
        raise OperationalError("select", {}, Exception("x"))
    monkeypatch.setattr(CandleStore, "read", broken)
    rig.run(60)
    assert rig.held[ETH] > 0 and rig.stop == D("1504.63")
    monkeypatch.setattr(CandleStore, "read", read)
    rig.run(12)
    assert rig.ex.flat and rig.last.reason == Why.AT_MIDDLE


# --- lượt của tuần ở cổng duyệt -------------------------------------------------------------------

@pytest.mark.parametrize(("bar", "want"), [
    (MONDAY - H4, "reversal-1"), (MONDAY, "range-1"), (MONDAY + timedelta(days=7), "breakout-1"),
    (MONDAY + timedelta(days=14), "reversal-1")])
def test_only_the_rule_on_duty_is_approved(sqlite_file_repo, monkeypatch, bar, want):
    """Nến đóng đúng 7 giờ sáng thứ Hai đã thuộc tuần mới; nến trước đó, dù xét sau, vẫn tuần cũ."""
    monkeypatch.setattr(drill, "NEEDED", 0)
    rig = BotRig(sqlite_file_repo)
    rig.turn = rotation.turn
    rig.ex.t += (bar - rig.ex.clock()).total_seconds() + 50 * 60
    rig.save()
    rig.ex.price[ETH] = D("1546.22")
    rig.results = [x for name in registry.RUNNING for x in (
        result(BTC, bar=bar, strategy=name), result(ETH, offer(bar=bar, strategy=name), bar=bar,
                                                    strategy=name))]
    made = {d.proposal.strategy: d for d in rig.approver.run_once()}
    assert made.pop(want).outcome is Outcome.APPROVED
    assert {d.reasons[0] for d in made.values()} == {"NOT_TURN"} and len(made) == 2
    assert len(rig.book) == 1  # luật ngoài lượt không giữ chỗ trong sổ rủi ro


@pytest.mark.parametrize("demo", [True, False])
def test_the_app_follows_the_calendar(pg_repo, cfg, demo):  # noqa: F811
    """App thật, không chèn lượt giả: 24/12/2026 thuộc tuần của ``reversal-1``. Không có bot tiền
    giả thì không luân phiên, và không luật nào được duyệt."""
    jobs, ex = JobLogStore(pg_repo), DemoExchange()
    ex.t += (BAR - ex.clock()).total_seconds() + 60
    for i, name in enumerate(registry.RUNNING):
        r = result(ETH, offer(bar=BAR, strategy=name), bar=BAR, strategy=name)
        jobs.write(JobRow(f"j{i}", f"e{i}", registry.JOBS[name], name, JobState.SUCCEEDED, 1,
                          r.computed_at, None, r.model_dump(mode="json")))
    c = web(pg_repo, cfg, ex, keys=KEYS if demo else DemoTradeSetup.NO_KEY)
    made = {d.proposal.strategy: set(d.reasons) for d in c.app.state.approver.run_once()}
    assert set(made) == set(registry.RUNNING)
    off = {name for name, why in made.items() if "NOT_TURN" in why}
    assert off == ({"breakout-1", "range-1"} if demo else set())
    assert all(("STRATEGY_NOT_PASSED" in why) is not demo for why in made.values())


def test_new_rules_never_touch_real_money():
    """Không có ở danh sách tiền thật, dù ai thêm tên vào cũng phải qua một quyết định khác."""
    assert registry.PASSED == frozenset() == registry.enabled()
