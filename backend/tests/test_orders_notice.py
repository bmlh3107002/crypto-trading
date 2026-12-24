"""NTF-05 (case 8-C16): thông báo đề xuất lệnh, đang tắt."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

import crypto_trading
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import EconomicEvent, SafetyState, Side, SourceStatus, Timeframe
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.contracts.risk_profile import RiskProfile, RiskSettings
from crypto_trading.contracts.strategy import (
    EntryProblem,
    StrategyResult,
    TradeProposal,
    proposal_id,
)
from crypto_trading.ingestion.live import Quote
from crypto_trading.notify import orders, texts
from crypto_trading.notify.notice import Notice, Pending
from crypto_trading.notify.orders import Orders, OrderSources, enabled, recent_proposals
from crypto_trading.notify.sender import compose
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.risk.sizing import Refusal
from crypto_trading.safety.entry_gate import BlockReason, EntryBlock
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.market_facts import RulesStore
from crypto_trading.storage.notices import Once
from crypto_trading.storage.risk_profile import RiskProfileStore
from crypto_trading.strategy import registry
from tests.test_alerts import ETH, db  # noqa: F401
from tests.test_auth import HASH, URL
from tests.test_market_facts import BTC, TEST, rules
from tests.wording import content

BAR = datetime(2026, 12, 23, 4, 0, tzinfo=UTC)  # 11:00 giờ VN
MIN = timedelta(minutes=1)
NOW = BAR + MIN
OK = SourceStatus.HEALTHY


def offer(strategy="v9", side=Side.LONG, symbol=ETH, close="1545", stop="1463.153", **kw):
    s = side.sign
    return TradeProposal(
        proposal_id=proposal_id(strategy, symbol, BAR), strategy=strategy, symbol=symbol, side=side,
        bar_close=BAR, created_at=BAR + timedelta(seconds=30), expires_at=BAR + 60 * MIN,
        close=D(close), level=D(close) - s * 5, atr=D("41"), stop=D(stop), max_drift=D("20"), **kw)


class World:
    """Mọi thứ đều cho phép; test đổi từng cái."""

    def __init__(self, passed=frozenset({"v9"})):
        self.list, self.blocks, self.state = [offer()], [], SafetyState.ACTIVE
        self.quote = (Quote(NOW, D("1546.22"), D("1546.23")), OK)
        self.profile = RiskProfile(paper_capital=D(1000), risk_percent=D(2), max_leverage=30,
                                   daily_loss_percent=5, weekly_loss_percent=10,
                                   version=1, at=BAR, actor="user")
        self.rules = rules(TEST, ETH)
        self.asked, self.passed, self.sent = [], passed, set()
        self.boot()

    def boot(self):
        self.orders = Orders(OrderSources(
            SimpleNamespace(blocks=lambda: self.blocks), lambda: self.state, self._read,
            lambda s: self.quote, lambda: self.profile, lambda s: self.rules),
            Once(lambda ids: self.sent & set(ids)), "TESTNET", passed=self.passed)

    def _read(self, name, now):
        self.asked.append(name)
        if isinstance(self.list, Exception):
            raise self.list
        return self.list

    def text(self, now=NOW):
        got = self.orders.due(now)
        assert len(got) == 1
        content(got[0].body)
        return got[0].body


@pytest.fixture
def w():
    return World()


# --- ba khóa -------------------------------------------------------------------------------------


def test_switched_off_no_strategy_has_passed():
    # Thêm tên vào PASSED là bật tin vào lệnh: cần kết quả kiểm và một DEC người dùng duyệt.
    assert orders.PASSED == frozenset() and enabled() == frozenset()
    w = World(orders.PASSED)
    w.list = [offer("breakout-1"), offer("v9")]
    assert w.orders.due(NOW) == [] and w.asked == []


def test_v1_is_blocked_even_if_listed_by_mistake():
    w = World(frozenset({"breakout-1", "v9"}))
    w.list = [offer("breakout-1")]
    assert w.orders.due(NOW) == [] and w.asked == ["v9"]


def test_nothing_can_switch_it_on_from_outside():
    src = Path(crypto_trading.__file__).parent
    assert "environ" not in (src / "notify/orders.py").read_text(encoding="utf-8")
    assert "passed=" not in (src / "api/app.py").read_text(encoding="utf-8")


def test_only_while_the_proposal_is_open(w):
    assert w.orders.due(BAR + timedelta(seconds=29)) == []
    assert w.orders.due(BAR + 60 * MIN) == []
    assert len(w.orders.due(BAR + 60 * MIN - timedelta(seconds=1))) == 1


def test_each_proposal_once_even_after_restart(w):
    n = w.orders.due(NOW)[0]
    assert (n.kind, n.urgent, n.expires_at) == ("ORDER", False, BAR + 60 * MIN)
    assert w.orders.due(NOW + MIN) == []
    w.sent = {n.notice_id}
    w.boot()
    assert w.orders.due(NOW + 2 * MIN) == []


def test_database_error_delays_but_does_not_lose_it(w):
    keep, w.list = w.list, OperationalError("x", {}, Exception())
    with pytest.raises(OperationalError):
        w.orders.due(NOW)
    w.list = keep
    assert len(w.orders.due(NOW + MIN)) == 1


# --- nội dung ------------------------------------------------------------------------------------


def test_full_message(w):
    # Tính tay: vào xấu nhất 1546,23 × 1,0002 = 1546,539246; SL xấu nhất 1463,16 × 0,999 =
    # 1461,69684. Lỗ một ETH = 84,842406 + 0,0005 × 3008,236086 + 0,001 × 1546,539246 = 87,893063.
    # 20 USDT / 87,893063 = 0,2275 → 0,227 ETH; lỗ 19,9517; giá trị 351,064409.
    # x11: ký quỹ 31,914946, trừ funding 0,351064 còn 31,563882. Thanh lý = (351,064409 −
    # 31,563882) / (0,227 × 0,996) = 1413,1439. x12 thì 1424,9, quá gần SL (DEC-35).
    assert w.text() == (
        "💡 ĐỀ XUẤT LỆNH, CHƯA GỬI LÊN SÀN\n\n"
        "📌 ETHUSDT · LONG (mua) · chiến lược v9\n"
        "💵 Giá lúc 11:01: 1.546,23\n"
        "🛑 SL: 1.463,16\n"
        "📦 Khối lượng: 0,227 ETH (351 USDT)\n"
        "⚖️ Đòn bẩy: x11\n"
        "💥 Giá thanh lý: 1.413,15\n"
        "📉 Lỗ nếu chạm SL: 19,96 USDT, gồm phí và trượt giá\n"
        "🧮 Tính theo vốn giả lập 1.000 USDT, rủi ro 2 %\n"
        "⌛ Hết hạn: 12:00\n\n"
        "Chưa qua bước duyệt lệnh.\n"
        "Đây là kết quả tính của bot, không phải lời khuyên mua bán.\n\n"
        "🕒 11:01 · 23/12/2026 · Testnet")


def test_short_uses_the_bid_and_rounds_the_stop_down(w):
    w.list = [offer(side=Side.SHORT, close="1547", stop="1628.849")]
    text = w.text()
    assert "ETHUSDT · SHORT (bán) · " in text and "Giá lúc 11:01: 1.546,22\n" in text
    assert "SL: 1.628,84\n" in text
    liq = D(text.split("thanh lý: ")[1].split("\n")[0].replace(".", "").replace(",", "."))
    assert liq > D("1628.84")


def test_never_above_the_leverage_the_user_set(w):
    w.profile = w.profile.model_copy(update={"max_leverage": 5})
    assert "Đòn bẩy: x5\n" in w.text()


def test_the_users_big_numbers_do_not_reach_the_bots_proposal(w):  # CL-C75, DEC-87
    normal = w.text()
    w.boot()
    w.profile = w.profile.model_copy(update={"risk_percent": D(100), "max_leverage": 125})
    assert w.text() == normal and "rủi ro 2 %" in normal


def test_missing_numbers_are_named_not_guessed(w):
    w.profile = None
    text = w.text()
    assert "THIẾU: chưa đặt hồ sơ rủi ro nên chưa tính được khối lượng, đòn bẩy, giá thanh lý, " \
           "mức lỗ.\n" in text
    assert "Khối lượng:" not in text and "Đòn bẩy:" not in text
    w.boot()
    w.profile, w.quote, w.rules = World().profile, (w.quote[0], SourceStatus.STALE), None
    text = w.text()
    assert "Giá lúc 11:01: THIẾU, giá đang đứng\n🛑 SL: 1.463,153\n" in text  # chưa có bước giá
    assert "THIẾU: không có giá lúc này, không có quy định của sàn nên" in text
    w.boot()
    w.quote = (None, SourceStatus.MISSING)
    assert "THIẾU, giá đang đứng" in w.text()


def test_order_that_cannot_be_sized(w):
    w.profile = w.profile.model_copy(update={"paper_capital": D(50)})
    text = w.text()
    # Lệnh nhỏ nhất của sàn: xem test_sizing; ở đây chỉ kiểm lời văn và số làm tròn lên.
    assert "KHÔNG ĐẶT ĐƯỢC với vốn giả lập 50 USDT, rủi ro 2 %: lệnh nhỏ nhất của sàn vẫn lỗ quá " \
           "mức cho phép, cần ít nhất " in text


def test_bug_in_sizing_still_reports_the_proposal(w, monkeypatch):
    monkeypatch.setattr(orders, "size_order", lambda **k: 1 / 0)
    assert "THIẾU: không tính được khối lượng.\n" in w.text()


def test_says_when_entry_is_not_possible_right_now(w):
    w.state = SafetyState.HALTED
    w.blocks = [EntryBlock(BlockReason.CALENDAR_HIGH, event=EconomicEvent.PCE),
                EntryBlock(BlockReason.PRICE_STALE, ETH), EntryBlock(BlockReason.CANDLES_BAD, ETH),
                EntryBlock(BlockReason.FUNDING_HIGH, BTC)]
    w.quote = (Quote(NOW, D("1570"), D("1570.01")), OK)
    assert "LÚC NÀY KHÔNG VÀO ĐƯỢC: bot đang dừng khẩn; đang tạm chặn (tin mạnh, thiếu dữ " \
           "liệu); giá đã chạy quá xa giá tín hiệu.\n" in w.text()


def test_minutes_left_are_counted_when_sending(w):
    n = w.orders.due(NOW)[0]
    assert "\n⏳ Còn 59 phút.\n\n🕒 11:01" in compose([Pending(n)], "TESTNET", NOW)
    late = compose([Pending(n)], "TESTNET", NOW + 20 * MIN)
    assert "\n⏱ Tin tới trễ 20 phút.\n⏳ Còn 39 phút.\n\n🕒" in late
    other = Notice("x", "REMIND", NOW, "a\nb", expires_at=NOW + MIN)
    assert "Còn" not in compose([Pending(other)], "TESTNET", NOW)


def test_every_code_has_words():
    assert set(texts.REFUSAL) == {r.value for r in Refusal}
    assert set(texts.ENTRY_PROBLEM) == {r.value for r in EntryProblem}


# --- DB thật -------------------------------------------------------------------------------------


def result(p, computed=None):
    at = computed or p.created_at
    p = p.model_copy(update={"created_at": at})
    return StrategyResult(
        strategy=p.strategy, symbol=p.symbol, timeframe=Timeframe.H4, as_of=BAR, computed_at=at,
        expires_at=BAR + 240 * MIN, status=OK, close=p.close, atr=p.atr, channel_high=p.level,
        channel_low=D(1), signal=p.side, proposal=p).model_dump(mode="json")


def add(repo, job, p, at, version="v9"):
    s = JobLogStore(repo)
    for state, r in ((JobState.RUNNING, None), (JobState.SUCCEEDED, result(p, at))):
        s.write(JobRow(job, f"e{job}", "STRATEGY", version, state, 1, at, None, r))


def test_every_rule_that_may_trade_has_its_own_job():
    """Thiếu loại job thì đề xuất của luật đó không bao giờ được đọc ra."""
    assert registry.PASSED | registry.FAILED | registry.DEMO_ONLY <= set(registry.JOBS)
    assert len(set(registry.JOBS.values())) == len(registry.JOBS)


def test_through_the_real_backend(db, monkeypatch):  # noqa: F811
    monkeypatch.setitem(registry.JOBS, "v9", "STRATEGY")
    add(db, "a", offer(), NOW)
    add(db, "b", offer(), NOW + MIN)  # tính lại cùng một nến: giữ bản đầu
    add(db, "c", offer("breakout-1", symbol=BTC, close="70000", stop="69000"), NOW, "breakout-1")
    assert [p.created_at for p in recent_proposals(JobLogStore(db), "v9", NOW + 2 * MIN)] == [NOW]
    assert recent_proposals(JobLogStore(db), "v9", NOW + timedelta(hours=25)) == []
    RulesStore(db).save(TEST, rules(TEST, ETH), BAR)
    RiskProfileStore(db).save(RiskSettings(
        paper_capital=D(1000), risk_percent=D(2), max_leverage=30,
        daily_loss_percent=5, weekly_loss_percent=10), after=0, at=BAR, actor="user")

    def run():
        got, at = [], [NOW + MIN]
        app = create_app(db, load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL}),
                         binance_env=TEST, clock=lambda: at[0],
                         telegram=SimpleNamespace(put=got.extend))
        for _ in range(3):
            at[0] += timedelta(seconds=10)
            app.state.alerts.run_once()
        return app.state.alerts, [n for n in got if n.kind == "ORDER"]
    watcher, got = run()
    assert got == [] and watcher._errors == {}  # đúng như bản đang chạy: tắt
    monkeypatch.setattr(Orders.__init__, "__kwdefaults__", {"passed": frozenset({"v9"})})
    watcher, got = run()
    assert len(got) == 1 and watcher._errors == {}
    body = got[0].body
    for want in ("ETHUSDT · LONG (mua) · chiến lược v9", "THIẾU, giá đang đứng", "SL: 1.463,16",
                 "THIẾU: không có giá lúc này nên", "bot đang tạm dừng", "thiếu dữ liệu"):
        assert want in body, want
