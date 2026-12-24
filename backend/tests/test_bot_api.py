"""EXE-06: trang "Bot tự đánh", bảng lịch lãi lỗ và tin Telegram của bot tiền giả."""

from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction as F
from types import SimpleNamespace

import httpx
import pytest
from binance_gateway.ratelimit import RateGuard
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, SafetyState, Side, SourceStatus
from crypto_trading.config.account import AccountSetup
from crypto_trading.config.demo_trade import KEY_VAR, SECRET_VAR, DemoTradeSetup, load_demo_trade
from crypto_trading.contracts.demo_profile import DemoSettings
from crypto_trading.execution.bot import DemoBot, by_rule, summary
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.ingestion.live import Quote
from crypto_trading.notify import texts
from crypto_trading.notify.bot_trades import BLIND, BOT, BotSources, BotTrades
from crypto_trading.notify.notice import BOT_DRILL, notice_id
from crypto_trading.risk import policy
from crypto_trading.risk.budget import day_start
from crypto_trading.storage.notices import NoticeStore, Once
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.strategy import drill, registry
from tests import trades_oracle as oracle
from tests.account_exchange import Exchange, income
from tests.bot_rig import BAR, ETH, H4, BotRig
from tests.demo_exchange import DemoExchange
from tests.keeper_rig import KEYS, LOST
from tests.test_alerts import cfg, db  # noqa: F401
from tests.test_auth import PASSWORD, URL, login
from tests.test_review import MIN, NOW, history
from tests.wording import content

D = Decimal
TEST, MAIN = BinanceEnv.TESTNET, BinanceEnv.MAINNET
HOUR = 3600
GOOD = {"paper_capital": 100, "risk_percent": 15, "max_leverage": 50, "daily_loss_percent": 15,
        "weekly_loss_percent": 15}


def web(repo, cfg, ex=None, *, env=TEST, keys=KEYS, **kw) -> TestClient:  # noqa: F811
    ex = ex or DemoExchange()
    app = create_app(repo, cfg, binance_env=env, disk_paths=(), clock=ex.clock, demo_keys=keys,
                     demo_desk=lambda k: DemoDesk(k, guard=RateGuard(ex.clock), clock=ex.clock,
                                                  transport=httpx.MockTransport(ex)), **kw)
    return TestClient(app, base_url=URL, headers={"Origin": URL})


def save(c, after=0, **over):
    assert c.post("/api/auth/reauth", json={"password": PASSWORD}).status_code == 200
    return c.post("/api/bot/profile", json=GOOD | {"after": after} | over)


@pytest.fixture
def client(sqlite_file_repo, cfg):  # noqa: F811
    c = web(sqlite_file_repo, cfg)
    login(c)
    return c


# --- xem và lưu năm số --------------------------------------------------------------------------

def test_needs_login(sqlite_file_repo, cfg):  # noqa: F811
    c = web(sqlite_file_repo, cfg)
    assert c.get("/api/bot").status_code == 401
    assert c.post("/api/bot/profile", json=GOOD | {"after": 0}).status_code == 401
    assert c.get("/api/account/calendar").status_code == 401


def test_first_look(client):
    v = client.get("/api/bot").json()
    assert (v["setup"], v["safety"], v["drills"], v["drills_needed"]) == ("READY", "PAUSED", 0, 100)
    assert (v["trade"], v["profile"], v["budget"], v["history"], v["days"]) == (
        None, None, None, [], [])


@pytest.mark.parametrize(("env", "keys", "setup"), [
    (TEST, DemoTradeSetup.NO_KEY, "NO_KEY"), (TEST, DemoTradeSetup.REAL_KEY, "REAL_KEY"),
    (TEST, DemoTradeSetup.BAD_SECRET, "BAD_KEY"), (MAIN, KEYS, "NOT_TESTNET")])
def test_without_a_demo_key_the_rest_still_works(sqlite_file_repo, cfg, env, keys, setup):  # noqa: F811
    ex = DemoExchange()
    c = web(sqlite_file_repo, cfg, ex, env=env, keys=keys)
    login(c)
    assert c.get("/api/bot").json()["setup"] == setup
    assert save(c).status_code == 409 and c.get("/api/risk").status_code == 200
    assert ex.calls == []


def test_saving_needs_the_password_every_time(client, sqlite_file_repo):
    body = GOOD | {"after": 0}
    assert client.post("/api/bot/profile", json=body).status_code == 403
    v = save(client).json()
    assert {k: float(v["profile"][k]) for k in GOOD} == GOOD and v["profile"]["version"] == 1
    assert client.post("/api/bot/profile", json=body | {"after": 1}).status_code == 403
    assert [(a.action, a.outcome.value) for a in sqlite_file_repo.audit()][:3] == [
        ("bot.profile", "REJECTED"), ("bot.profile", "ACCEPTED"), ("bot.profile", "REJECTED")]


def test_double_click_and_old_screen(client):
    assert save(client).status_code == 200
    assert save(client, 0).status_code == 409  # bấm lần hai từ màn hình cũ
    assert save(client, 1).json()["profile"]["version"] == 1  # không đổi gì
    assert save(client, 1, risk_percent=5).json()["profile"]["version"] == 2
    assert save(client, 1, risk_percent=7).status_code == 409


@pytest.mark.parametrize("over", [
    {"max_leverage": 126}, {"max_leverage": 0}, {"risk_percent": 101}, {"paper_capital": 0},
    {"daily_loss_percent": 0}, {"weekly_loss_percent": None}, {"extra": 1}, {"after": -1},
    {"after": True}])
def test_bad_numbers_are_refused(client, over):
    assert save(client, **over).status_code == 422
    assert client.get("/api/bot").json()["profile"] is None


def test_demo_numbers_do_not_touch_the_real_profile(client):
    save(client)
    assert client.get("/api/risk").json() == {"profile": None}
    assert client.get("/api/bot").json()["budget"] is not None
    # Cổng duyệt giữ chỗ trong đúng sổ tiền giả, không phải sổ của tiền thật.
    approver = client.app.state.approver
    assert approver._ledger.budget().day.limit == 15
    assert approver._src.drilling()  # chưa đủ lệnh tập thì chiến lược chưa được vào lệnh


def test_size_uses_the_worse_of_the_two_prices(sqlite_file_repo, cfg):  # noqa: F811
    """Sàn demo là nơi nhận lệnh nhưng giá tính từ sàn thật: lấy giá xấu hơn; không đọc được giá
    demo thì coi như không có giá, không tính bằng giá sàn thật."""
    ex, live = DemoExchange(), [Quote(BAR, D("1546.1"), D("1546.2")), SourceStatus.HEALTHY]
    feed = SimpleNamespace(prices=SimpleNamespace(quote=lambda s: tuple(live)))
    quote = web(sqlite_file_repo, cfg, ex, live_feed=feed).app.state.approver._src.quote
    for mark, bid, ask in (("1550", "1546.1", "1550"), ("1540", "1540", "1546.2")):
        ex.price[ETH] = D(mark)
        q, status = quote(ETH)
        assert (q.bid, q.ask, status) == (D(bid), D(ask), SourceStatus.HEALTHY)

    def down(m, p, q):
        raise LOST
    ex.on_call = down
    assert quote(ETH) == (None, SourceStatus.MISSING)
    live[:] = None, SourceStatus.STALE
    assert quote(ETH) == (None, SourceStatus.STALE)


def test_emergency_stop_wakes_the_bot(sqlite_file_repo, cfg, monkeypatch):  # noqa: F811
    got = []
    monkeypatch.setattr(DemoBot, "kick", lambda self: got.append(1))
    client = web(sqlite_file_repo, cfg)
    login(client)
    client.post("/api/safety", json={"action": "PAUSE"})
    assert got == []
    r = client.post("/api/safety", json={"action": "HALT"})
    assert r.status_code == 200, r.text
    assert got == [1]


def test_the_page_shows_what_the_exchange_says(sqlite_file_repo, cfg):  # noqa: F811
    rig = BotRig(sqlite_file_repo)
    rig.run(3 * HOUR + 60)
    c = web(sqlite_file_repo, cfg, rig.ex)
    login(c)
    v = c.get("/api/bot").json()
    assert v["drills"] == len(v["history"]) == 3
    assert sum(D(d["result"]) for d in v["days"]) == sum(D(t["result"]) for t in v["history"])
    assert v["history"][0]["closed_at"] > v["history"][1]["closed_at"]
    t = rig.bot.view().trade
    assert t.protected and t.filled and t.margin == D("3.1") and t.mark == rig.ex.price[t.symbol]
    assert t.liquidation == 1400
    rig.run(35 * 60)  # hết 30 phút giữ, chưa tới giờ kế
    assert rig.ex.flat and rig.bot.view().trade is None


def test_long_history_is_cut_but_still_counted(sqlite_file_repo, monkeypatch):
    monkeypatch.setattr("crypto_trading.execution.bot.SHOWN", 2)
    rig = BotRig(sqlite_file_repo)
    rig.run(3 * HOUR + 60)
    v = rig.bot.view()
    assert (len(v.history), v.more, sum(d.closed for d in v.days)) == (2, 1, 3)


def test_missing_stop_is_shown_as_missing(sqlite_file_repo):
    """SL biến mất, sàn không nhận cả SL mới lẫn lệnh đóng: trang phải nói chưa có SL."""
    rig = BotRig(sqlite_file_repo)
    rig.run(60)
    assert rig.bot.view().trade.protected
    for a in rig.ex.algos:
        a["algoStatus"] = "CANCELED"

    def no_orders(method, path, params):
        if method == "POST":
            raise LOST
    rig.ex.on_call = no_orders
    rig.run(30)
    t = rig.bot.view().trade
    assert t.filled and not t.protected and t.closing
    rig.ex.on_call = None
    rig.run(30)
    assert rig.ex.flat and rig.bot.view().trade is None


def test_the_real_thread_starts_and_stops(sqlite_file_repo, cfg):  # noqa: F811
    class Live(DemoExchange):
        def clock(self):
            return datetime.now(UTC)
    with web(sqlite_file_repo, cfg, Live()) as c:
        login(c)
        for _ in range(100):
            v = c.get("/api/bot").json()
            if v["waiting"] is not None:
                break
            __import__("time").sleep(0.05)
        assert (v["waiting"], v["problem"]) == ("NOT_ACTIVE", None) and D(v["balance"]) == 5000


def test_keys_come_from_their_own_variables():
    key, secret = "a" * 64, "b" * 64
    env = {KEY_VAR: key, SECRET_VAR: secret}
    assert not isinstance(load_demo_trade(env), DemoTradeSetup)
    real = env | {"CT_ACCOUNT_ENV": "MAINNET", "CT_ACCOUNT_API_KEY": key}
    assert load_demo_trade(real) is DemoTradeSetup.REAL_KEY


# --- lịch lãi lỗ --------------------------------------------------------------------------------

def test_calendar_of_the_real_account(db, cfg):  # noqa: F811
    x = Exchange()
    x.now = NOW - timedelta(days=3)
    feed = x.feed(MAIN)
    c = web(db, cfg, None, account=feed, account_setup=AccountSetup.READY)
    login(c)
    v = c.get("/api/account/calendar").json()
    assert (v["status"], v["read_at"], v["days"]) == ("OK", None, [])
    assert date.fromisoformat(v["since"]) == day_start(DemoExchange().clock()).date() \
        - timedelta(days=89)


def test_calendar_without_a_key(client):
    assert client.get("/api/account/calendar").json() == {
        "status": "OFF", "env": None, "since": None, "read_at": None, "days": []}


def days_of(x: Exchange, **kw):
    from crypto_trading.account.review import by_day
    return {d.day.isoformat(): d for d in by_day(history(x, **kw))}


def at(day: int, h: int = 5, m: int = 0) -> datetime:
    return datetime(2026, 12, day, h, m, tzinfo=UTC)


def test_day_turns_at_seven_in_the_morning_vietnam():
    x = Exchange()
    x.incomes += [income("-1.5", "REALIZED_PNL", at(21, 23, 59)),
                  income("2", "REALIZED_PNL", at(22, 0, 0)),
                  income("-0.25", "COMMISSION", at(22, 0, 0)),
                  income("0.1", "FUNDING_FEE", at(22, 16)),
                  income("1000", "TRANSFER", at(23)), income("-7", "WELCOME_BONUS", at(23))]
    got = days_of(x)
    assert {k: v.result for k, v in got.items()} == {
        "2026-12-21": D("-1.5"), "2026-12-22": D("1.85")}  # nạp rút không phải lãi lỗ


def test_fee_in_an_unknown_coin_is_marked():
    x = Exchange()
    x.incomes += [income("3", "REALIZED_PNL", at(22)),
                  income("-0.001", "COMMISSION", at(22), asset="BNB")]
    [d] = days_of(x).values()
    assert (d.result, d.partial) == (3, True)
    [d] = days_of(x, prices={"BNB": "600"}).values()
    assert (d.result, d.partial) == (D("2.4"), False)


def test_day_with_missing_fills_keeps_the_money_but_not_the_count():
    from crypto_trading.account.review import by_day
    from crypto_trading.storage.account_trades import Gap
    x = Exchange()
    x.incomes += [income("-11", "REALIZED_PNL", at(21)), income("-0.1", "COMMISSION", at(22))]
    got = by_day(history(x), [Gap("ETHUSDT", "7", at(21))])
    assert [(d.day.day, d.result, d.closed, d.partial) for d in got] == [
        (21, D("-11"), None, False), (22, D("-0.1"), 0, False)]


def test_calendar_asks_the_store_what_is_missing(pg_repo):
    """Sổ lãi lỗ đã đọc xong mà lần khớp thì chưa: số lệnh là chưa rõ, không phải 0."""
    from crypto_trading.account import parse
    from crypto_trading.account.review import Reviews
    from crypto_trading.storage.account_income import IncomeStore
    from crypto_trading.storage.account_trades import TradeStore
    x = Exchange()
    x.now = NOW
    book, trades = IncomeStore(pg_repo), TradeStore(pg_repo)
    feed = x.feed(MAIN, book, trades)
    book.add(MAIN, feed.account, [parse.income(income("-11", "REALIZED_PNL", at(21)))])
    [d] = Reviews(feed, book, trades, clock=lambda: NOW).calendar().days
    assert (d.day.day, d.result, d.closed) == (21, -11, None)


def test_calendar_matches_an_independent_sum():
    """Cộng lại bằng phân số từ các dòng gốc của sàn, không dùng hàm nào của app."""
    rng = random.Random(24)
    for _ in range(30):
        x = Exchange()
        x.now = NOW - timedelta(days=20)
        for _ in range(rng.randrange(1, 12)):
            qty = str(rng.choice(["0.01", "0.02", "0.5"]))
            x.now += timedelta(hours=rng.randrange(1, 30))
            a, b = rng.choice([("", "-"), ("-", "")])
            x.deal(a + qty, str(rng.randrange(1500, 1600)))
            x.now += timedelta(minutes=rng.randrange(1, 2000))
            x.deal(b + qty, str(rng.randrange(1500, 1600)))
        want: dict[str, F] = {}
        for r in x.incomes:
            if r["incomeType"] in ("REALIZED_PNL", "COMMISSION", "FUNDING_FEE"):
                d = datetime.fromtimestamp(int(r["time"]) // 1000, UTC).date().isoformat()
                want[d] = want.get(d, F(0)) + F(r["income"])
        got = days_of(x)
        assert {k: F(v.result) for k, v in got.items()} == want
        assert sum(v.closed for v in got.values()) == sum(
            t["end"] is not None for t in oracle.trades(x.trades, x.incomes, {}))


# --- tin Telegram -------------------------------------------------------------------------------

@pytest.fixture
def rig(sqlite_file_repo, monkeypatch) -> BotRig:
    monkeypatch.setattr(drill, "NEEDED", 0)
    return BotRig(sqlite_file_repo)


class Mail:
    """Phần gửi tin, đọc sổ thật của ``rig``; ``known``: các mã đã xếp hàng, sống qua khởi động."""

    def __init__(self, rig: BotRig) -> None:
        self.rig, self.known = rig, set()
        self.boot()

    def boot(self) -> None:
        r = self.rig
        self.bot = BotTrades(BotSources(
            r.bot.store, lambda: r.bot.desk.shown, r.bot.profile, r.bot.ledger.budget,
            lambda: (r.bot.keeper.trade is not None and r.bot.keeper.trade.end is None,
                     r.bot.keeper.read_at)), Once(lambda ids: self.known & set(ids)), "TESTNET")

    def due(self) -> list:
        got = self.bot.due(self.rig.ex.clock())
        self.known |= {n.notice_id for n in got}
        for n in got:
            content(n.body)
        return got


def test_messages_of_one_trade(rig):
    mail, ex = Mail(rig), rig.ex
    rig.save(capital=200)
    rig.signal()
    rig.run(12, approve=True)
    [n] = mail.due()
    [sent] = rig.entries
    qty, entry = D(sent["quantity"]), D("1546.32")
    # Tự tính lại bằng phân số: chạm SL 1.463,16, trượt 0,1 %, phí 0,05 % hai đầu.
    out = F("1463.16") * (1 - F(1, 1000))
    loss = F(qty) * (F(entry) - out + F(5, 10000) * (F(entry) + out))
    assert n.kind == BOT and not n.urgent
    assert timedelta(hours=11, minutes=59) < n.expires_at - ex.clock() <= timedelta(hours=12)
    # Bốn dòng đầu đủ để biết chiều, giá vào, SL và mất bao nhiêu.
    assert n.body.startswith(
        "🟢 LONG ETH · ĐÃ VÀO LỆNH\n\n"
        f"📌 LONG (mua) ETHUSDT, đòn bẩy x{sent_leverage(ex)}\n"
        "💵 Giá vào: 1.546,32\n"
        "🛑 SL: 1.463,16, đã đặt trên sàn\n"
        f"📉 Nếu chạm SL: khoảng lỗ {vn(loss)} USDT\n\n📦 Khối lượng: ")
    assert mail.due() == []
    mail.boot()  # khởi động lại: không gửi lại
    assert mail.due() == []

    ex.go(ETH, "1463")
    rig.run(30)
    [n] = mail.due()
    lost = rig.book[-1].pnl
    assert n.title == f"❌ LỖ {vn(-lost)} USDT · LONG ETH · ĐÃ ĐÓNG LỆNH"
    assert f": lỗ {vn(-lost)} USDT" in n.body and "Lý do đóng: chạm SL." in n.body
    left = fell(entry, rig.closed.price)
    assert f"Giá vào 1.546,32 → giá ra {texts.price(rig.closed.price)} (giảm {left} %)" in n.body
    share = str((lost / 2).quantize(D("0.01"))).replace(".", ",")
    assert f" ({share} % vốn bạn nhập)" in n.body, n.body


def fell(entry, out) -> str:
    """Phần trăm giá giảm, tính riêng bằng phân số, làm tròn tới 0,01."""
    cents = round((F(entry) - F(out)) / F(entry) * 10000)
    return f"{cents // 100},{cents % 100:02d}".rstrip("0").rstrip(",")


def test_a_winning_short_reads_as_short_and_as_a_win(rig):
    """Lệnh bán có lãi khi giá **giảm**: tiêu đề phải là LÃI và SHORT, không lẫn với chiều giá."""
    mail, ex = Mail(rig), rig.ex
    rig.save()
    rig.signal(side=Side.SHORT)
    rig.run(12, approve=True)
    [n] = mail.due()
    assert n.title == "🔴 SHORT ETH · ĐÃ VÀO LỆNH"
    assert "📌 SHORT (bán) ETHUSDT, đòn bẩy x" in n.body and "Nếu chạm SL: khoảng lỗ " in n.body
    ex.price[ETH] = D(1450)
    rig.bot.keeper.move_stop(D(1500))
    rig.run(12)
    [n] = mail.due()
    assert n.title == "🔁 SHORT ETH · ĐÃ DỜI SL" and "Nếu chạm SL mới: khoảng lãi " in n.body
    ex.go(ETH, "1501")
    rig.run(30)
    [n] = mail.due()
    won, c = rig.book[-1].pnl, rig.closed
    assert won > 0
    cents = F(won) * 100 // 1  # tiền lãi làm tròn xuống
    shown = f"{cents // 100},{cents % 100:02d}".rstrip("0").rstrip(",")
    assert n.title == f"✅ LÃI {shown} USDT · SHORT ETH · ĐÃ ĐÓNG LỆNH"
    assert f"→ giá ra {texts.price(c.price)} (giảm {fell(c.entry, c.price)} %)" in n.body


@pytest.mark.parametrize(("entry", "out", "words"), [
    ("1550", "1550", ""), ("1550", "1550.01", " (tăng chưa tới 0,01 %)"),
    ("2000", "1990", " (giảm 0,5 %)"),
    ("2000", "2025", " (tăng 1,25 %)"), ("0", "5", "")])
def test_how_far_the_price_went(entry, out, words):
    """Giá không đổi thì không ghi chiều nào; tính theo giá **vào**."""
    from crypto_trading.notify.bot_trades import _moved_by
    assert _moved_by(D(entry), D(out)) == words


def vn(loss) -> str:
    """Số tiền có thể mất: làm tròn **lên** tới 0,01."""
    cents = -(-F(loss) * 100 // 1)
    return f"{cents // 100},{cents % 100:02d}"


def sent_leverage(ex: DemoExchange) -> int:
    return ex.margin["leverage"]


def test_moved_stop_is_told_once(rig):
    mail = Mail(rig)
    rig.save()
    rig.signal()
    rig.run(12, approve=True)
    mail.due()
    rig.ex.price[ETH] = D(1600)
    rig.bot.keeper.move_stop(D(1550))
    rig.run(12)
    [n] = mail.due()
    assert n.body.startswith("🔁 LONG ETH · ĐÃ DỜI SL\n\n🛑 SL: 1.463,16 → 1.550")
    rig.ex.algos[-1]["algoStatus"] = "CANCELED"  # SL mất, bot đặt lại ở mức cũ: không phải dời
    rig.run(30)
    assert mail.due() == []
    rig.ex.go(ETH, "1549")
    rig.run(30)
    [n] = mail.due()
    assert "Lý do đóng: chạm SL đã dời." in n.body


def test_entry_is_told_even_if_the_exchange_stays_silent(rig):
    """Đợi giá khớp tối đa 40 giây, rồi vẫn báo và nói rõ là chưa có giá."""
    mail = Mail(rig)
    rig.save()
    rig.signal()
    rig.approver.run_once()
    rig.beat()

    def down(m, p, q):
        raise LOST
    rig.ex.on_call = down
    assert rig.bot.keeper.trade.safe and mail.due() == []
    rig.run(45)
    [n] = mail.due()
    assert n.title == "🟢 LONG ETH · ĐÃ VÀO LỆNH"
    assert "Giá vào: sàn chưa cho biết" in n.body and "Nếu chạm SL" not in n.body


def test_drill_gives_one_silent_message(sqlite_file_repo):
    rig = BotRig(sqlite_file_repo)
    mail = Mail(rig)
    rig.run(60)
    assert mail.due() == []
    rig.run(HOUR - 120)
    [n] = mail.due()
    way = "LONG" if rig.entries[0]["side"] == "BUY" else "SHORT"
    assert n.kind == BOT_DRILL and n.title.endswith(f" · {way} ETH · ĐÃ ĐÓNG LỆNH TẬP")
    assert "hết 30 phút giữ" in n.body and "vốn bạn nhập" not in n.body


def test_old_things_are_not_told(rig):
    rig.save()
    rig.signal()
    rig.run(12, approve=True)
    rig.ex.go(ETH, "1463")
    rig.run(30)
    rig.ex.t += 13 * HOUR
    assert Mail(rig).due() == []


def test_only_the_recent_part_of_a_long_trade_is_told(rig):
    """Vào lệnh từ hôm qua, Telegram vừa bật lại: chỉ báo việc đóng, không báo vào lệnh nữa."""
    rig.save()
    rig.signal()
    rig.run(12, approve=True)
    rig.ex.t += 13 * HOUR
    rig.ex.go(ETH, "1463")
    rig.run(30)
    [n] = Mail(rig).due()
    assert n.title.startswith("❌ LỖ ") and n.title.endswith(" · LONG ETH · ĐÃ ĐÓNG LỆNH")


def test_unknown_result_is_not_invented(rig):
    mail = Mail(rig)
    rig.save()
    rig.signal()
    rig.run(12, approve=True)
    rig.ex.fault["GET", "/fapi/v1/income"] = [("drop", LOST)] * 200
    rig.ex.go(ETH, "1463")
    rig.run(200)
    n = mail.due()[-1]
    assert rig.ex.flat
    assert n.title == "⚠️ CHƯA RÕ LÃI LỖ · LONG ETH · ĐÃ ĐÓNG LỆNH"
    assert "Sau phí" not in n.body
    [t] = rig.bot.view().history
    assert t.result is None and rig.bot.view().days[0].partial
    assert rig.book[-1].pnl < 0  # sổ vẫn khóa theo mức dự phòng


def test_blind_while_holding(rig):
    mail = Mail(rig)
    look = lambda: mail.bot.blind(rig.ex.clock())[BLIND].bad  # noqa: E731
    rig.run(12)
    assert not look()
    rig.save()
    rig.signal()
    rig.run(12, approve=True)

    def down(m, p, q):
        raise LOST
    rig.ex.on_call = down
    rig.run(100)
    assert not look()
    rig.run(40)
    assert look()
    rig.ex.on_call = None
    rig.run(12)
    assert not look()
    rig.ex.go(ETH, "1463")
    rig.run(30)
    rig.ex.on_call = down
    rig.run(600)
    assert rig.bot.keeper.trade.end is not None and not look()  # không giữ lệnh thì khỏi báo


@pytest.mark.parametrize(("rule", "name", "latest", "why"), [
    # Nến tín hiệu đóng 19:00 giờ VN thứ Năm 24/12.
    ("reversal-1", "Đảo chiều", "19:00 29/12", "đã giữ đủ 5 ngày"),
    ("range-1", "Phá khung đầu ngày", "07:00 25/12",
     "tới 7 giờ sáng, luật này không giữ qua ngày")])
def test_messages_say_which_rule_and_when_it_ends(rig, rule, name, latest, why):  # EXE-08
    mail = Mail(rig)
    rig.turn = lambda at: rule
    rig.save()
    rig.signal(rule=rule)
    rig.run(12, approve=True)
    [n] = mail.due()
    assert f"📐 Luật: {name}\n" in n.body and f"⏰ Chậm nhất {latest} thì bot tự đóng" in n.body
    left = (rig.bot.view().trade.exit_at - rig.ex.clock()).total_seconds()
    rig.ex.t += left - 5
    assert mail.due() == [] and rig.held
    rig.run(100)
    [n] = mail.due()
    assert f"📐 Luật: {name}\n" in n.body and n.body.count(f"Lý do đóng: {why}.") == 1
    assert "30 phút" not in n.body


def test_breakout_has_no_time_limit_in_the_message(rig):
    mail = Mail(rig)
    rig.save()
    rig.signal()
    rig.run(12, approve=True)
    [n] = mail.due()
    assert "📐 Luật: Phá vỡ giá\n" in n.body and "Chậm nhất" not in n.body


def test_results_of_each_rule_by_hand():
    def closed(source, got):
        return SimpleNamespace(source=source, result=None if got is None else D(got))
    done = [closed("drill-1", "-0.02"), closed("reversal-1", "5.5"), closed("drill-1", "-0.03"),
            closed("reversal-1", None), closed("reversal-1", "-2.25"), closed("range-1", None)]
    assert [(r.source, r.closed, r.unknown, r.result) for r in by_rule(done)] == [
        ("drill-1", 2, 0, D("-0.05")), ("breakout-1", 0, 0, 0), ("reversal-1", 3, 1, D("3.25")),
        ("range-1", 1, 1, 0)]


def test_the_page_says_whose_week_it_is(rig):
    t = rig.bot.view().turn
    assert (t.strategy, t.then) == ("reversal-1", "range-1")
    assert t.until == datetime(2026, 12, 28, tzinfo=UTC)


def test_morning_totals_leave_the_drills_out(sqlite_file_repo, monkeypatch):
    rig = BotRig(sqlite_file_repo)
    mail = Mail(rig)
    rig.run(2 * HOUR)
    assert mail.bot.lines(rig.ex.clock())[1] == "🧪 Lệnh tập: 2/100."
    monkeypatch.setattr(drill, "NEEDED", 2)
    lines = mail.bot.lines(rig.ex.clock())
    assert lines[1].startswith("🧪 Luật tuần này: Đảo chiều.") and len(lines) == 2


def test_every_exit_reason_has_words():
    from crypto_trading.execution.keeper import Why
    from crypto_trading.notify.bot_trades import TIME_UP, WHY
    assert {w.value for w in Why} - set(WHY) == {Why.UNKNOWN.value}  # đúng nghĩa là "chưa rõ"
    assert set(TIME_UP) | {"breakout-1"} == {"drill-1", *registry.RUNNING}
    assert set(texts.RULE) == {"drill-1", *registry.RUNNING}
    assert set(registry.JOBS.values()) <= set(texts.JOB)


def test_morning_lines(rig):
    mail = Mail(rig)
    now = rig.ex.clock
    # 24/12/2026 thuộc tuần của ``reversal-1`` theo lịch.
    turn = "🧪 Luật tuần này: Đảo chiều. Từ 07:00 28/12: Phá khung đầu ngày."
    assert mail.bot.lines(now()) == ["🧪 Bot tiền giả: 24 giờ qua không đóng lệnh nào.", turn]
    rig.save()
    rig.signal()
    rig.run(12, approve=True)
    rig.ex.go(ETH, "1463")
    rig.run(30)
    first, week, so_far, left = mail.bot.lines(now())
    assert first.startswith("🧪 Bot tiền giả: đóng 1 lệnh, lỗ 14,") and week == turn
    assert so_far.startswith("🧪 Từ đầu tới nay: Phá vỡ giá 1 lệnh, lỗ 14,")
    assert left.startswith("🧪 Tiền giả còn được lỗ hôm nay: 0,")
    rig.ex.t += 25 * HOUR
    assert mail.bot.lines(now())[0] == "🧪 Bot tiền giả: 24 giờ qua không đóng lệnh nào."


def test_notices_survive_in_the_database(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(drill, "NEEDED", 0)
    rig, store = BotRig(db), NoticeStore(db)
    mail = Mail(rig)
    mail.bot._once = Once(store.known)
    rig.save()
    rig.signal()
    rig.run(12, approve=True)
    [n] = mail.due()
    store.add([n])
    mail.bot._once = Once(store.known)
    assert mail.due() == []
    assert n.notice_id == notice_id(BOT, "", rig.bot.store.history()[0][-1].event_id)


# --- năm số của người dùng, tính lại bằng chương trình khác -------------------------------------

def test_budget_matches_an_independent_program(sqlite_file_repo):
    """Phần ``allowed`` của sổ demo, tính lại bằng phân số từ danh sách lãi lỗ."""
    rng = random.Random(7)
    clock = SimpleNamespace(t=at(21, 1))
    from crypto_trading.storage.risk_profile import DEMO, RiskProfileStore
    s = dict(paper_capital=100, risk_percent=9, max_leverage=50, daily_loss_percent=20,
             weekly_loss_percent=35)
    RiskProfileStore(sqlite_file_repo, DEMO).save(DemoSettings(**s), after=0, at=at(20),
                                                  actor="user")
    led = RiskLedger(sqlite_file_repo, clock=lambda: clock.t, book=DEMO)
    done: list[tuple[datetime, F]] = []
    for i in range(60):
        clock.t += timedelta(minutes=rng.randrange(1, 400))
        now, b = clock.t, led.budget()
        day0 = now.replace(hour=0, minute=0)
        week0 = day0 - timedelta(days=now.weekday())
        cap = F(100) + sum(p for _, p in done)

        def left(start, pct):
            before = F(100) + sum(p for t, p in done if t < start)  # noqa: B023
            return max(F(0), before * pct / 100
                       + sum(p for t, p in done if t >= start))  # noqa: B023
        want = min(cap * 9 / 100, left(day0, 20), left(week0, 35))
        if b.lock is None:
            assert abs(F(b.allowed) - want) < F(1, 10**7), (i, b)
        else:
            assert b.allowed == 0
            continue
        if want < F(1, 2):
            continue
        assert led.reserve(f"{i:040x}", ETH, Side.LONG, b.allowed)
        pnl = D(rng.randrange(-int(b.allowed * 100), int(b.allowed * 120))) / 100
        led.close(f"{i:040x}", pnl)
        done.append((now, F(pnl)))
    assert len(done) > 15


def test_costs_used_in_messages_are_the_policy():
    c = policy.COSTS
    assert (c.taker_fee, c.stop_slippage) == (D("0.0005"), D("0.001"))


def test_summary_of_a_closed_trade(rig):
    rig.save()
    trade_id = rig.signal()
    rig.run(12, approve=True)
    t = summary(rig.bot.store.events(trade_id))
    assert (t.result, t.closed_at, t.exit) == (None, None, None) and t.side is Side.LONG
    assert json.loads(t.model_dump_json())["first_stop"] == "1463.16"
    assert rig.safety.state is SafetyState.ACTIVE and BAR + H4 > t.sent_at and MIN
