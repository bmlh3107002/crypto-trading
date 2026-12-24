"""MAN-04: canh lệnh người dùng đang mở. Bảng case CL-C29.. ở ``docs/giai-doan/CL-canh-lenh.md``.

Sàn giả → ``AccountFeed`` thật → ``AlertWatcher`` thật, chạy theo nhịp 10 giây. Mọi tin đều qua phép
kiểm khung và chữ của ``Rig.put``.
"""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from crypto_trading.account import feed as feed_mod
from crypto_trading.account.books import LossBooks
from crypto_trading.account.feed import ReadProblem
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.common.time import utcnow
from crypto_trading.contracts.account import AccountPosition, AccountSnapshot, ExitKind, ExitOrder
from crypto_trading.contracts.account import Protection as Pr
from crypto_trading.contracts.risk_profile import RiskProfile, RiskSettings
from crypto_trading.notify import held as held_mod
from crypto_trading.notify import texts, watch
from crypto_trading.notify.held import HELD_RULES, Held, HeldSources, key
from crypto_trading.notify.notice import Pending
from crypto_trading.notify.sender import choose
from crypto_trading.risk.open_risk import open_risk, position_loss
from crypto_trading.risk.policy import COSTS
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.risk_profile import RiskProfileStore
from tests.account_exchange import Exchange, algo, income, recorded_exit, recorded_short, risk
from tests.telegram_server import fake_telegram
from tests.test_alerts import STEP, Rig, cfg, db, kinds, one, sender, wait_for  # noqa: F401
from tests.test_auth import URL
from tests.wording import content

MAIN, TEST = BinanceEnv.MAINNET, BinanceEnv.TESTNET
SEC, MIN, H = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)
SL = algo()  # bán ở 1.500, đủ 0,364


def short(**over):
    """Bán ETH giá 1.550, thanh lý 1.630."""
    return risk(amt="-0.364", entryPrice="1550.0", markPrice="1540.0", liquidationPrice="1630.0",
                notional="-560.56", **over)


class HRig(Rig):
    def __init__(self, repo=None, env=MAIN):
        self.x, self.env = Exchange(), env
        self.capital: D | None | Exception = D(1000)
        self.ends: dict = {}
        self.reading, self.numbers = True, {}
        super().__init__(repo)

    def boot(self):
        super().boot()
        self.x.now, self.next_read = self.now, self.now
        self.x.funding_due = self.now + 8 * H
        self.feed = self.x.feed(self.env)
        self.held = Held(HeldSources(self.feed.view, self.env, self._profile,
                                     lambda s: self.ends.get(s, (True, None)), self.feed.funding,
                                     LossBooks(self.feed, self._profiles, clock=lambda: self.now
                                               ).view))
        self.w._src = replace(self.w._src, held=self.held)

    def _capital(self):
        if isinstance(self.capital, Exception):
            raise self.capital
        return self.capital

    def _profile(self):
        """Vốn ở đây có thể lẻ hơn hai số: có test cần đứng đúng ranh giới."""
        capital, each = self._capital(), self.numbers.get("risk_percent", D(2))
        return None if capital is None else SimpleNamespace(paper_capital=capital,
                                                            open_risk_percent=each)

    def _profiles(self):
        capital = self._capital()
        return [] if capital is None else [RiskProfile(**{
            "paper_capital": capital, "risk_percent": 2, "max_leverage": 30, "version": 1,
            "daily_loss_percent": 5, "weekly_loss_percent": 10,
            "at": datetime(2026, 1, 1, tzinfo=UTC), "actor": "user"} | self.numbers)]

    def long(self, until):
        """Nhiều giờ trôi qua: nhịp thưa tới sát ``until``, rồi nhịp thật."""
        out = []
        while self.now + timedelta(minutes=3) < until:
            out += self.tick(step=timedelta(minutes=2))
        return out + self.tick(int((until - self.now) / STEP))

    def tick(self, n=1, step=STEP):
        out = []
        for _ in range(n):
            self.now += step
            self.x.now = self.now
            self.scanner.scanned_at = self.now
            if self.reading and self.now >= self.next_read:
                self.next_read = self.now + timedelta(seconds=self.feed.run_once())
            out += self.w.run_once()
        return out

    def rich(self):
        """Vốn lớn: mức 2 % không vướng, để xem riêng các luật khác."""
        self.capital = D(100_000)
        self.x.pay("99000", "TRANSFER")
        return self

    def hold(self, *risks, orders=()):
        self.x.risks, self.x.algos = list(risks), list(orders)
        return self


@pytest.fixture
def h():
    return HRig().ready()


def names(new):
    """Loại sự cố, bỏ phần cặp; tin nhắc lại ghi là ``lại`` hoặc ``nặng``."""
    out = []
    for n in new:
        k = n.kind.partition(":")[0]
        if k == "REPEAT":
            k = "lại" if n.body[0] == "🔁" else "nặng"
        out.append(k + ("/hết" if n.closes else ""))
    return out


def sent(new):
    """Bỏ các tin chỉ ghi sổ (hết hạn ngay)."""
    return [n for n in new if n.expires_at is None or n.expires_at - n.at >= SEC]


# --- thiếu SL (CL-C29 … CL-C32) ------------------------------------------------------------------

def test_no_stop_after_one_minute(h):
    h.hold(risk())
    assert h.tick(6) == []  # 0–50 giây: còn đang đặt SL
    n = one(h.tick())
    assert n.urgent and n.expires_at is None
    assert n.body == (
        "🚨 LỆNH THIẾU SL · ETH (LONG)\n\n"
        "Giá vào 1.550, giá hiện tại 1.540.\n"
        "Trên sàn không có SL nào che được lệnh này.\n"
        "Giá thanh lý: 1.469,75.\n"
        "Giá đi ngược tới cùng thì mất khoảng 31,35 USDT, 3,2 % vốn (mức của bạn là 2 %).\n"
        "Bot không đặt SL hộ được.\n"
        "Bắt đầu từ 12:04.\n\n🕒 12:05 · 23/12/2026 · Tài khoản thật")


def test_stop_placed_within_a_minute_says_nothing(h):
    h.hold(risk())
    assert h.tick(5) == []
    h.x.algos = [SL]
    assert h.mins(30) == []


def test_stop_added_later_ends_it(h):
    h.hold(risk())
    n = one(h.tick(7))
    h.x.algos = [SL]
    assert h.tick() == []
    end = one(h.tick())
    assert end.closes == n.notice_id and end.urgent
    assert end.title == "✅ LỆNH ĐÃ CÓ ĐỦ SL · ETH (LONG)"
    assert "SL ở 1.500, che hết 0,364 ETH." in end.body
    assert h.mins(60) == []


def test_stop_removed_is_told_after_half_a_minute(h):
    h.hold(risk(), orders=[SL])
    assert h.mins(5) == []
    h.x.algos = []
    assert h.tick(3) == []
    assert "Trên sàn không có SL nào" in one(h.tick()).body


def test_moving_the_stop_says_nothing(h):
    """Sửa SL trên app: sàn hủy lệnh cũ rồi đặt lệnh mới."""
    h.hold(risk(), orders=[SL])
    h.mins(5)
    for trigger in ("1505.00", "1510.00", "1502.00"):
        h.x.algos = []
        assert h.tick(2) == []
        h.x.algos = [algo(trigger=trigger)]
        assert h.mins(2) == []


def test_partial_stop_and_getting_worse(h):
    h.hold(risk(), orders=[algo(quantity="0.200")])
    n = one(h.mins(2))
    assert "SL ở 1.500 chỉ che 0,2 trên 0,364 ETH. Còn 0,164 ETH không có SL." in n.body
    h.x.algos = []  # mất nốt phần còn lại: báo ngay, không đợi lượt nhắc
    assert h.tick() == []
    worse = one(h.tick())
    assert worse.urgent and worse.title == "🚨 LỆNH THIẾU SL (CẬP NHẬT) · ETH (LONG)"
    assert "Trên sàn không có SL nào" in worse.body
    h.x.algos = [algo(quantity="0.200")]  # đỡ hơn: không phải việc gấp, đợi lượt nhắc
    assert h.mins(5) == []


def test_adding_to_a_position_leaves_part_without_stop(h):
    h.hold(risk(), orders=[SL])
    h.mins(5)
    h.x.risks = [risk(amt="0.500")]
    assert h.tick(3) == [] and "Còn 0,136 ETH không có SL." in one(h.mins(1)).body


def test_closing_part_of_a_position_keeps_it_covered(h):
    h.hold(risk(), orders=[SL])
    h.mins(5)
    h.x.risks = [risk(amt="0.100")]
    assert h.mins(20) == []


@pytest.mark.parametrize("orders,words", [
    ([algo("TAKE_PROFIT_MARKET", "1600.00")], "Có chốt lời ở 1.600, nhưng đó không phải SL."),
    ([algo(trigger="1460.00")],
     "SL ở 1.460 nằm sau giá thanh lý: lệnh bị thanh lý trước khi SL kịp chạy."),
    ([algo("TRAILING_STOP_MARKET")],
     "Có lệnh chặn lỗ chạy theo giá (trailing). Bot chưa chắc nó đã chạy nên không tính là SL."),
    ([algo(side="BUY")], "Trên sàn không có SL nào che được lệnh này."),
    ([algo(algoStatus="CANCELED")], "Trên sàn không có SL nào che được lệnh này."),
])
def test_what_does_not_count_as_a_stop_is_explained(h, orders, words):
    h.hold(risk(), orders=orders)
    assert words in one(h.mins(2)).body


def test_limit_stop_counts_and_says_it_may_not_fill(h):
    h.hold(risk())
    h.mins(2)
    h.x.algos = [algo("STOP", price="1499.00")]
    end = one(h.mins(1))
    assert end.closes and "SL là lệnh giới hạn: giá chạy quá nhanh thì" in end.body


def test_recorded_take_profit_below_a_short_is_not_a_stop():
    """Lần thử 23/12: người dùng tưởng lệnh chốt lời dưới giá vào của lệnh bán là SL."""
    h = HRig(env=TEST).ready()
    h.hold(recorded_short(), orders=[recorded_exit("TAKE_PROFIT_MARKET", "46600.00")])
    n = one([n for n in h.mins(2) if n.kind.startswith("NO_STOP")])
    assert n.title == "🚨 LỆNH THIẾU SL · BTC (SHORT)" and n.body.endswith("· Tài khoản thử")
    assert "Có chốt lời ở 46.600, nhưng đó không phải SL." in n.body
    assert "Giá thanh lý: 51.305,424." in n.body
    h.x.algos.append(recorded_exit("STOP_MARKET", "47750.00"))
    assert [n.title for n in h.mins(1) if n.closes] == ["✅ LỆNH ĐÃ CÓ ĐỦ SL · BTC (SHORT)"]


# --- nhắc lại (CL-C33, CL-C34) -------------------------------------------------------------------

def test_repeats_every_15_minutes(h):
    h.hold(risk())
    first = one(h.tick(7))
    got = h.mins(60)
    assert names(got) == ["lại"] * 4
    assert [n.at - first.at for n in got] == [15 * MIN * i for i in range(1, 5)]
    assert got[0].title == "🔁 CHƯA HẾT: LỆNH THIẾU SL · ETH (LONG)"
    assert "Bắt đầu từ 12:04.\nNhắc lại mỗi 15 phút tới khi hết." in got[0].body
    assert all(not n.urgent and n.expires_at == n.at + 15 * MIN for n in got)


def test_repeat_shows_the_numbers_of_now(h):
    h.hold(risk())
    h.tick(7)
    h.x.risks = [risk(markPrice="1520.5")]
    h.x.algos = [algo("TAKE_PROFIT_MARKET", "1600.00")]
    again = one(h.mins(15))
    assert "giá hiện tại 1.520,5." in again.body and "chốt lời ở 1.600" in again.body


def test_restart_does_not_repeat_early_nor_forget(pg_url):
    repo = SqlRepository(create_engine(pg_url, pool_size=2))
    try:
        h = HRig(repo).ready()
        h.hold(risk())
        first = one(h.tick(7))
        assert names(h.mins(20)) == ["lại"]
        h.boot()
        h.queue.clear()
        h.mins(8)  # tới phút 28: lượt 15 phút có mã trùng nên DB bỏ qua
        with repo.engine.connect() as c:
            n = c.exec_driver_sql("SELECT count(*) FROM notices WHERE kind LIKE 'REPEAT:%%'")
            assert n.scalar() == 1
        assert names(h.mins(4))[-1:] == ["lại"]
        h.x.algos = [SL]
        end = one(h.mins(1))
        assert end.closes == first.notice_id
        # Đếm cảnh báo của tin tóm tắt không tính tin nhắc lại.
        assert h.store.opened_since(first.at - H, exclude=("HELLO", "REPEAT"))[0] == 1
    finally:
        repo.engine.dispose()


def test_worse_just_before_a_repeat_does_not_ring_twice(h):
    h.hold(risk(), orders=[algo(quantity="0.200")])
    one(h.mins(2))
    h.mins(13)
    h.x.algos = []
    got = h.mins(10)
    assert names(got) == ["nặng"]
    assert names(h.mins(8)) == ["lại"]


def test_stop_placed_while_a_repeat_waits_in_the_queue():
    """Telegram đang chậm: "chưa hết" không được tới sau "đã có đủ SL"."""
    h = HRig().ready()
    h.hold(risk())
    first = h.tick(7)
    again = h.mins(15)
    h.x.algos = [SL]
    end = h.mins(1)
    drops, batch = choose([Pending(n) for n in (*again, *end)], h.now, 20)
    assert [p.notice for p, _ in drops] == again and [p.notice for p in batch] == end
    drops, _ = choose([Pending(n) for n in (*first, *again)], h.now, 20)
    assert drops == []


def test_repeat_expires_instead_of_piling_up(h):
    h.hold(risk())
    first = h.tick(7)
    got = h.mins(120)
    drops, batch = choose([Pending(n) for n in (*first, *got)], h.now, 20)
    assert len(got) == 8 and len(drops) >= 7 and [p.notice for p in batch] == first


def test_new_trouble_after_the_end_is_not_dropped_with_the_old_one(h):
    """Telegram hỏng suốt: lần đầu đã hết, lần sau lại bị và nặng thêm. Tin nặng thêm phải còn."""
    h.hold(risk(), orders=[algo(quantity="0.2")])
    queue = h.mins(2)
    h.x.algos = [algo()]
    queue += h.mins(1)
    h.x.algos = [algo(quantity="0.2")]
    queue += h.mins(2)
    h.x.algos = []
    worse = h.mins(1)
    assert names(worse) == ["nặng"] and "LỆNH THIẾU SL" in one(worse).title
    drops, _ = choose([Pending(n) for n in (*queue, *worse)], h.now, 20)
    assert worse[0].notice_id not in {p.notice.notice_id for p, _ in drops}
    h.x.algos = [algo()]
    drops, _ = choose([Pending(n) for n in (*queue, *worse, *h.mins(1))], h.now, 20)
    assert worse[0].notice_id in {p.notice.notice_id for p, _ in drops}  # hết lần hai: thôi


# --- đóng, mở lại, đổi chiều (CL-C35) ------------------------------------------------------------

def test_closed_position_is_not_called_protected(h):
    h.hold(risk())
    n = one(h.tick(7))
    h.hold()
    end = one(h.mins(1))
    assert end.closes == n.notice_id and end.title == "🔔 LỆNH ĐÃ ĐÓNG · ETH (LONG)"
    assert "Sàn không còn lệnh này" in end.body and "SL ở" not in end.body
    assert h.mins(60) == []


def test_closing_with_many_alerts_sends_one_message(h):
    h.hold(risk(markPrice="1475.0"))  # không SL và gần thanh lý
    assert sorted(names(h.tick(7))) == ["NEAR_LIQ", "NO_STOP"]
    h.hold()
    got = h.mins(5)
    assert sorted(names(got)) == ["NEAR_LIQ/hết", "NO_STOP/hết"]
    assert len(sent(got)) == 1 and h.store.still_open(tuple(HELD_RULES)) == []


def test_closing_the_last_position_does_not_say_within_the_limit(h):
    """Gặp thật trên demo 24/12: đóng lệnh xong còn thêm tin "đã trong mức lỗ"."""
    h.hold(risk(), orders=[algo(trigger="1497.00")])
    assert names(h.mins(2)) == ["OPEN_RISK"]
    h.x.algos = []
    assert names(h.mins(2)) == ["NO_STOP"]
    h.hold()
    got = h.mins(5)
    assert sorted(names(got)) == ["NO_STOP/hết", "OPEN_RISK/hết"]
    assert one(sent(got)).title == "🔔 LỆNH ĐÃ ĐÓNG · ETH (LONG)"
    assert h.store.still_open(tuple(HELD_RULES)) == []


def test_last_of_two_positions_closed_much_later(h):
    sol = risk("SOLUSDT", "2", entryPrice="100", markPrice="101", liquidationPrice="92",
               notional="202", isolatedWallet="18.5")
    h.hold(risk(), sol, orders=[algo(trigger="1470.5")])
    h.mins(3)
    h.x.risks = [risk()]
    assert "🔔 LỆNH ĐÃ ĐÓNG · SOL (LONG)" in [n.title for n in sent(h.mins(10))]
    h.x.algos = []
    h.mins(2)
    h.hold()
    assert [n.title for n in sent(h.mins(5))] == ["🔔 LỆNH ĐÃ ĐÓNG · ETH (LONG)"]


def test_over_the_limit_with_stops_then_all_closed(h):
    h.hold(risk(), orders=[algo(trigger="1497.00")])
    h.mins(2)
    h.hold()
    end = one(h.mins(5))
    assert end.title == "🔔 KHÔNG CÒN LỆNH NÀO ĐANG MỞ" and "✅" not in end.body
    assert "Sàn không còn lệnh nào đang mở nên cảnh báo này đã hết." in end.body


def test_near_liquidation_without_stop_repeats_once_not_twice(h):
    h.hold(risk(markPrice="1475.0"))
    h.mins(2)
    got = h.mins(30)
    assert names(got) == ["lại", "lại"] and all("SẮP BỊ THANH LÝ" in n.title for n in got)
    h.x.risks = [risk()]  # giá quay lại: tới lượt nhắc thiếu SL
    assert "🔁 CHƯA HẾT: LỆNH THIẾU SL · ETH (LONG)" in [n.title for n in h.mins(20)]


def test_reopened_position_gets_its_own_minute(h):
    h.hold(risk(), orders=[SL])
    h.mins(5)
    h.hold()
    h.mins(1)
    h.hold(risk())
    assert h.tick(6) == [] and names(h.tick()) == ["NO_STOP"]


def test_flipping_side_closes_one_and_opens_the_other(h):
    h.hold(risk())
    h.tick(7)
    h.hold(short())
    got = h.mins(2)
    assert [n.title for n in got] == ["🔔 LỆNH ĐÃ ĐÓNG · ETH (LONG)",
                                      "🚨 LỆNH THIẾU SL · ETH (SHORT)"]


def test_two_positions_have_separate_messages(h):
    h.hold(risk(), risk("SOLUSDT", "10", entryPrice="100", markPrice="101", liquidationPrice="92",
                        notional="1010", isolatedWallet="100"), orders=[SL])
    h.rich()
    assert one(h.mins(3)).title == "🚨 LỆNH THIẾU SL · SOL (LONG)"


# --- giá thanh lý (CL-C36, CL-C37) ---------------------------------------------------------------

def test_near_liquidation_at_two_thirds(h):
    # Vào 1.550, thanh lý 1.469,75: 2/3 quãng đường là 1.496,5.
    h.hold(risk(markPrice="1496.6"), orders=[SL])
    h.x.algos = [algo(trigger="1495.00")]
    assert [n for n in h.mins(5) if n.kind.startswith("NEAR")] == []
    h.x.risks = [risk(markPrice="1496.5")]
    n = one(h.tick())
    assert n.urgent and n.title == "🚨 LỆNH SẮP BỊ THANH LÝ · ETH (LONG)"
    assert content(n.body) == (
        "Giá hiện tại 1.496,5, giá thanh lý 1.469,75.\n"
        "Đã đi 66 % quãng đường từ giá vào tới giá thanh lý. Giá chạy thêm 1,8 % nữa là bị thanh "
        "lý.\nLệnh có SL che hết, SL chưa tới giá kích hoạt.\n"
        "Bị thanh lý thì mất khoảng 31,35 USDT, 3,2 % vốn (mức của bạn là 2 %).")


def test_near_liquidation_ends_only_when_clearly_away(h):
    h.hold(risk(markPrice="1490"), orders=[SL])
    h.mins(2)
    h.x.risks = [risk(markPrice="1505")]  # giữa 1/2 và 2/3: chưa nói gì
    assert h.mins(10) == []
    h.x.risks = [risk(markPrice="1520")]
    end = one(h.mins(2))
    assert end.title == "✅ GIÁ ĐÃ RỜI XA GIÁ THANH LÝ · ETH (LONG)"


def test_very_near_liquidation_is_told_again_at_once(h):
    h.hold(risk(markPrice="1490"), orders=[SL])
    h.mins(2)
    h.x.risks = [risk(markPrice="1477")]
    n = one(h.tick(2))
    assert n.urgent and "(CẬP NHẬT)" in n.title and "Đã đi 90 % quãng đường" in n.body


def test_short_side_and_past_liquidation(h):
    h.hold(short() | {"markPrice": "1631.0"}, orders=[algo(side="BUY", trigger="1600")])
    n = one([n for n in h.mins(1) if n.kind.startswith("NEAR")])
    assert "Đã đi 100 % quãng đường" in n.body and "Giá chạy thêm 0 % nữa" in n.body


def test_no_liquidation_price_makes_no_claim(h):
    h.hold(risk(liquidationPrice="0"), orders=[SL])
    assert h.mins(20) == []
    h.x.algos = []
    assert "Sàn chưa cho biết giá thanh lý." in one(h.mins(1)).body


def test_liquidation_beyond_entry_uses_the_first_distance(h):
    """Rút bớt ký quỹ khi đang lãi: giá thanh lý có thể nằm trên giá vào của lệnh mua."""
    # x18: quãng đường lúc mở 1.550 / 18 = 86,1.
    h.hold(risk(markPrice="1700", liquidationPrice="1600"), orders=[algo(trigger="1650")])
    assert h.mins(5) == []
    h.x.risks = [risk(markPrice="1625", liquidationPrice="1600")]
    assert names(h.tick()) == ["NEAR_LIQ"]


def test_liquidation_closer_than_one_and_a_half_stops(h):
    # 80,25 / 1,5 = 53,5 → SL xa hơn 1.496,5 là vướng.
    h.rich().hold(risk(), orders=[algo(trigger="1496.50")])
    assert h.mins(10) == []
    h.x.algos = [algo(trigger="1496.40")]
    n = one([n for n in h.mins(2) if n.kind.startswith("LIQ")])
    assert not n.urgent and n.title == "⚠️ GIÁ THANH LÝ QUÁ GẦN SL · ETH (LONG)"
    assert content(n.body).startswith(
        "Giá vào 1.550, SL 1.496,4, giá thanh lý 1.469,75.\n"
        "Giá thanh lý chỉ xa bằng 1,49 lần SL. Luật của bạn là ít nhất 1,5 lần.")
    assert [n for n in h.mins(60) if n.kind.startswith("LIQ")] == []  # không phải tin nặng
    h.x.algos = [algo(trigger="1500.00")]
    assert "✅ GIÁ THANH LÝ ĐÃ ĐỦ XA SL · ETH (LONG)" in [n.title for n in h.mins(1)]


def test_stop_in_profit_is_never_too_close(h):
    h.hold(risk(markPrice="1600", liquidationPrice="1549"), orders=[algo(trigger="1560")])
    assert h.mins(10) == []


# --- tổng có thể lỗ (CL-C38) ---------------------------------------------------------------------

def test_open_risk_over_two_percent(h):
    h.hold(risk(), orders=[SL])  # 50 × 0,364 + trượt giá + phí ≈ 19,02 USDT
    assert h.mins(5) == []
    h.x.algos = [algo(trigger="1497.00")]
    n = one(h.mins(2))
    assert not n.urgent and n.title == "⚠️ LỆNH ĐANG MỞ CÓ THỂ LỖ QUÁ MỨC"
    assert content(n.body).startswith(
        "Mọi lệnh cùng đi ngược thì mất khoảng 20,11 USDT, 2,1 % vốn. Mức của bạn là 2 %.\n"
        "• ETH (LONG): khoảng 20,11 USDT.")
    h.x.algos = [SL]
    assert one(h.mins(1)).title == "✅ LỆNH ĐANG MỞ ĐÃ TRONG MỨC LỖ"


def test_open_risk_counts_every_pair_and_names_the_ones_without_stop(h):
    h.hold(risk(), risk("SOLUSDT", "2", entryPrice="100", markPrice="101", liquidationPrice="92",
                        notional="202", isolatedWallet="18.5"), orders=[SL])
    n = one([n for n in h.mins(3) if n.kind.startswith("OPEN")])
    assert "mất khoảng 37,52 USDT, 3,8 % vốn" in n.body
    assert "• ETH (LONG): khoảng 19,02 USDT.\n• SOL (LONG): khoảng 18,5 USDT, thiếu SL." in n.body


def test_open_risk_grows_a_lot_is_told_again(h):
    h.hold(risk(), orders=[algo(trigger="1497.00")])
    h.mins(2)
    h.x.risks = [risk(amt="0.800", isolatedWallet="68.9")]
    h.x.algos = [algo(trigger="1497.00", quantity="0.800")]
    n = one([n for n in h.mins(3) if "MỨC" in n.title])
    assert not n.urgent and "(CẬP NHẬT)" in n.title and "4,5 % vốn" in n.body


def test_only_unprotected_positions_is_one_message_not_two(h):
    h.hold(risk())  # mất 3,2 % vốn: tin thiếu SL đã nói
    assert names(h.mins(10)) == ["NO_STOP"]


def test_stop_past_entry_carries_no_risk(h):
    h.hold(risk(markPrice="1700"), risk("SOLUSDT", "10", entryPrice="100", markPrice="150",
                                        liquidationPrice="92", notional="1500"),
           orders=[algo(trigger="1600"), algo(trigger="140", symbol="SOLUSDT", quantity="10")])
    assert h.mins(10) == []


@pytest.mark.parametrize("capital,wallet,told", [
    (D(1000), "1000", False), (D(900), "1000", True), (D(5000), "900", True), (None, "1000", False),
    (None, "900", True), (OperationalError("x", {}, Exception()), "900", True)])
def test_risk_is_measured_on_the_smaller_capital(capital, wallet, told):
    h = HRig().ready()
    h.capital = capital
    h.x.assets[0]["walletBalance"] = wallet
    h.hold(risk(), orders=[SL])  # 19,02 USDT
    assert names(h.mins(5)) == (["OPEN_RISK"] if told else [])


def test_database_down_still_tells_about_a_missing_stop(h):
    h.hold(risk())
    h.tick()
    h.capital = OperationalError("x", {}, Exception())
    assert "3,2 % vốn" in one(h.mins(2)).body  # vốn đọc được lần cuối


def test_margin_in_another_asset_is_not_converted(h):
    h.hold(risk("ETHUSDC", marginAsset="USDC"))
    n = one(h.mins(2))
    assert "Ký quỹ bằng USDC, bot không tính được có thể mất bao nhiêu." in n.body
    h.x.algos = [algo(symbol="ETHUSDC")]
    assert names(h.mins(5)) == ["NO_STOP/hết"]


# --- cross, hai chiều, nhiều loại tài sản (CL-C39) -----------------------------------------------

def test_cross_margin(h):
    h.x.margin["marginType"] = "CROSSED"
    h.hold(risk(isolatedWallet="0"), orders=[SL])
    n = one(h.mins(5))
    assert not n.urgent and n.title == "⚠️ LỆNH DÙNG KÝ QUỸ CHUNG"
    assert "Đang dùng ký quỹ chung (cross): ETH (LONG)." in n.body
    h.x.algos = []
    bad = one(h.mins(2))
    assert "Giá đi ngược tới cùng thì mất khoảng 1.000 USDT, 100 % vốn" in bad.body
    h.hold()
    assert [n.title for n in sent(h.mins(2))] == ["🔔 LỆNH ĐÃ ĐÓNG · ETH (LONG)"]
    assert h.store.still_open(tuple(HELD_RULES)) == []


def test_cross_ends_when_only_isolated_positions_remain(h):
    h.x.margin["marginType"] = "CROSSED"
    h.hold(risk(isolatedWallet="0"), orders=[SL])
    h.mins(5)
    h.x.margin["marginType"] = "ISOLATED"
    h.x.risks = [risk()]
    assert one(h.mins(2)).title == "✅ HẾT LỆNH DÙNG KÝ QUỸ CHUNG"


def test_account_modes_only_matter_while_holding(h):
    h.x.config |= {"dualSidePosition": True, "multiAssetsMargin": True}
    assert h.mins(10) == []
    h.hold(risk(side="LONG"), orders=[algo(positionSide="LONG")])
    assert sorted(n.title for n in h.mins(2)) == [
        "⚠️ KÝ QUỸ BẰNG NHIỀU LOẠI TÀI SẢN", "⚠️ TÀI KHOẢN Ở CHẾ ĐỘ HAI CHIỀU"]
    h.hold()
    assert h.mins(10) == []  # đóng lệnh chưa phải là đã tắt
    h.x.config |= {"dualSidePosition": False, "multiAssetsMargin": False}
    assert sorted(n.title for n in h.mins(2)) == [
        "✅ ĐÃ TẮT CHẾ ĐỘ HAI CHIỀU", "✅ ĐÃ TẮT KÝ QUỸ NHIỀU LOẠI TÀI SẢN"]


def test_hedged_sides_are_watched_apart(h):
    h.x.config["dualSidePosition"] = True
    h.hold(risk(side="LONG"), short() | {"positionSide": "SHORT"},
           orders=[algo(positionSide="LONG")])
    assert [n.title for n in h.mins(3) if n.urgent] == ["🚨 LỆNH THIẾU SL · ETH (SHORT)"]


# --- cặp sắp bị gỡ, funding (CL-C40, CL-C41) -----------------------------------------------------

def test_held_pair_to_be_delisted(h):
    h.hold(risk(), orders=[SL])
    h.ends["ETHUSDT"] = (False, None)
    assert h.mins(5) == []
    h.ends["ETHUSDT"] = (True, h.now + 26 * H)
    n = one(h.tick())
    assert n.urgent and n.title == "🚨 CẶP ĐANG GIỮ SẮP BỊ GỠ · ETH (LONG)"
    assert "Binance sẽ gỡ ETH lúc 14:09 24/12, còn 1 ngày 1 giờ." in n.body
    assert h.mins(100) == []  # không nhắc 15 phút một lần
    assert names(h.mins(30)) == ["nặng"]  # còn 24 giờ
    h.ends["ETHUSDT"] = (True, h.now + 80 * MIN)  # sàn dời sớm lên
    assert h.mins(19) == []
    assert "còn 59 phút" in one(h.mins(5)).body
    h.ends["ETHUSDT"] = (True, None)
    assert one(h.mins(2)).title == "✅ CẶP ĐANG GIỮ KHÔNG BỊ GỠ NỮA · ETH (LONG)"


def test_delisting_of_a_pair_not_held_is_silent(h):
    h.ends["ETHUSDT"] = (True, h.now + H)
    assert h.mins(30) == []


@pytest.mark.parametrize("amt,rate,told", [
    ("0.364", "0.00030000", True), ("0.364", "0.00029999", False), ("0.364", "-0.00500000", False),
    ("-0.364", "-0.00030000", True), ("-0.364", "0.00500000", False)])
def test_high_funding_only_when_paying(h, amt, rate, told):
    h.x.rate = rate
    h.hold(risk(amt=amt) if amt[0] != "-" else short(),
           orders=[SL if amt[0] != "-" else algo(side="BUY", trigger="1590")])
    got = h.mins(10)
    assert names(got) == (["FUNDING"] if told else [])
    if told:
        assert not got[0].urgent and content(got[0].body).startswith(
            "Bạn là bên trả: 0,03 % giá trị lệnh, khoảng 0,17 USDT mỗi kỳ.\nKỳ tới lúc 20:00.")


def test_funding_calms_down_slowly(h):
    h.x.rate = "0.00050000"
    h.hold(risk(), orders=[SL])
    h.mins(10)
    h.x.rate = "0.00010000"
    assert h.mins(20) == []
    assert one(h.mins(20)).title == "✅ HẾT PHẢI TRẢ FUNDING CAO · ETH (LONG)"


def test_contract_without_funding_or_unanswered(h):
    h.x.funding_due, h.x.rate = 0, "0.05"
    h.hold(risk(), orders=[SL])
    assert h.mins(10) == []
    h.x.answers["/fapi/v1/premiumIndex"] = httpx.Response(500, json={})
    assert h.mins(30) == []
    h.x.algos = []
    assert names(h.mins(2)) == ["NO_STOP"]  # hỏng funding không làm mất phần còn lại


# --- không đọc được tài khoản (CL-C42) -----------------------------------------------------------

DOWN = httpx.ConnectError("x")


def cut(h, on=True):
    h.x.answers = {"/fapi/v3/account": DOWN} if on else {}


def test_blind_while_holding(h):
    h.hold(risk(), orders=[SL])
    h.mins(5)
    cut(h)
    assert h.mins(1.5) == []
    n = one(h.mins(1))
    assert n.urgent and n.title == "🚨 BOT KHÔNG CANH ĐƯỢC LỆNH"
    assert content(n.body) == (
        "Không kết nối được Binance.\nLần cuối đọc được lúc 12:09, lúc đó đang giữ: ETH (LONG).\n"
        "Lúc này bot không biết SL còn hay mất.\n👉 Tự xem lệnh trên app Binance.")
    assert names(h.mins(30)) == ["lại", "lại"]
    cut(h, False)
    end = one(h.mins(3))
    assert end.title == "✅ BOT CANH LỆNH LẠI ĐƯỢC" and "Đang giữ: ETH (LONG)." in end.body


def test_short_cut_says_nothing_and_does_not_reset_the_count(h):
    h.hold(risk())
    h.tick(3)
    cut(h)
    assert h.tick(3) == []
    cut(h, False)
    assert names(h.mins(1)) == ["NO_STOP"]


def test_blind_never_ends_a_missing_stop(h):
    h.hold(risk())
    h.tick(7)
    cut(h)
    h.hold()  # đóng lệnh lúc bot không thấy
    got = h.mins(20)
    assert "NO_STOP/hết" not in names(got) and names(got).count("ACCOUNT_BLIND") == 1
    cut(h, False)
    assert "🔔 LỆNH ĐÃ ĐÓNG · ETH (LONG)" in [n.title for n in h.mins(3)]


def test_blind_without_positions_is_lighter_and_later(h):
    h.mins(5)
    cut(h)
    assert h.mins(14) == []
    n = one(h.mins(4))
    assert not n.urgent and n.title == "⚠️ BOT KHÔNG ĐỌC ĐƯỢC TÀI KHOẢN"
    assert "lúc đó không có lệnh nào đang mở" in n.body and h.mins(60) == []


def test_blind_since_start_is_told_once():
    h = HRig()
    cut(h)
    got = [n for n in h.mins(90) if n.kind != "HELLO"]
    assert names(got) == ["ACCOUNT_BLIND"]
    assert "Từ lúc app bật lên bot chưa đọc được lần nào" in got[0].body


@pytest.mark.parametrize("answer,words", [
    (httpx.Response(401, json={"code": -2015, "msg": "x"}), "Binance không nhận khóa xem tài"),
    (httpx.Response(200, json={}), "Binance trả số liệu bot không hiểu.")])
def test_blind_says_why(h, answer, words):
    h.hold(risk(), orders=[SL])
    h.mins(5)
    h.x.answers = {"/fapi/v3/account": answer}
    assert words in one(h.mins(4)).body


def test_key_that_can_withdraw_is_not_used_and_told(h):
    h.hold(risk(), orders=[SL])
    h.mins(5)
    h.x.key["enableWithdrawals"] = True
    n = one(h.mins(65))
    assert n.kind.startswith("ACCOUNT_BLIND") and "Khóa đang cho phép RÚT TIỀN." in n.body


def test_every_read_problem_has_words():
    assert set(texts.READ_PROBLEM) == {p.value for p in ReadProblem}


def test_machine_asleep_is_not_a_missing_stop(h):
    h.hold(risk(), orders=[SL])
    h.mins(5)
    h.now += 50 * MIN
    assert kinds(h.mins(4)) == ["SLEPT"]


# --- đổi khóa, bỏ khóa, khởi động lại (CL-C43) ---------------------------------------------------

@pytest.mark.parametrize("gone", [True, False])
def test_account_no_longer_watched(gone):
    h = HRig().ready()
    h.hold(risk(markPrice="1475.0"))
    first = h.tick(7)
    assert len(first) == 2
    h.env = TEST
    h.x.risks = []
    h.boot()
    if gone:
        h.w._src = replace(h.w._src, held=None)
    got = h.mins(5)
    assert {n.closes for n in got} == {n.notice_id for n in first}
    assert [n.title for n in sent(got)] == ["⚠️ BOT KHÔNG CÒN CANH LỆNH NÀY · ETH (LONG)"]
    assert h.store.still_open(tuple(HELD_RULES)) == []


def test_restart_while_bad_does_not_look_worse(h):
    h.hold(risk())
    h.tick(7)
    h.boot()
    assert h.mins(10) == []
    h.hold()
    assert one(h.mins(1)).title == "🔔 LỆNH ĐÃ ĐÓNG · ETH (LONG)"


# --- nhắc tin Mỹ (CL-C44) ------------------------------------------------------------------------

def test_what_is_held_in_one_line(h):
    assert HRig().held.summary().startswith("Chưa đọc được tài khoản nên không biết bạn có đang")
    assert h.held.summary() is None
    h.hold(risk(), short() | {"symbol": "SOLUSDT"}, risk("BTCUSDT"),
           orders=[SL, algo(symbol="BTCUSDT", quantity="0.1")])
    h.mins(1)
    assert h.held.summary() == ("📌 Bạn đang giữ: ETH (LONG), SOL (SHORT, không có SL), "
                                "BTC (LONG, SL không che hết).")
    t = HRig(env=TEST).ready()
    t.hold(risk(), orders=[SL])
    t.mins(1)
    assert t.held.summary() == "📌 Bạn đang giữ trên tài khoản thử: ETH (LONG)."


# --- đúng ngưỡng (đột biến chỉ ra) ---------------------------------------------------------------

def test_counts_are_changed_only_on_purpose():
    """(xấu mấy lần, tốt mấy lần, tốt mấy lần nếu vừa bị lại, nặng, nhắc 15 phút). Đổi thì sửa cả
    bảng ở thiết kế 25."""
    assert {k: (r.need, r.good, r.relapse_good, r.urgent, r.repeat == 15 * MIN)
            for k, r in HELD_RULES.items()} == {
        "NO_STOP": (2, 2, 2, True, True), "NEAR_LIQ": (1, 6, 30, True, True),
        "HELD_GONE": (1, 6, 6, True, False), "LIQ_CLOSE": (2, 2, 6, False, False),
        "OPEN_RISK": (2, 2, 6, False, False), "CROSS": (2, 2, 6, False, False),
        "HEDGE": (2, 2, 6, False, False), "MULTI": (2, 2, 6, False, False),
        "FUNDING": (1, 6, 12, False, False), "ACCOUNT_BLIND": (6, 6, 30, True, True),
        "ACCOUNT_IDLE": (90, 6, 30, False, False),
        "LOSS_DAY": (1, 2, 2, True, True), "LOSS_WEEK": (1, 2, 2, True, True),
        "NEAR_DAY": (2, 2, 30, False, False), "NEAR_WEEK": (2, 2, 30, False, False),
        "NO_LEDGER": (2, 6, 30, False, False)}


def test_near_liquidation_edges(h):
    # Quãng đường 80,25: còn một nửa là 1.509,875; còn một phần mười là 1.477,775.
    h.rich().hold(risk(markPrice="1477.776"), orders=[algo(trigger="1500")])
    h.mins(1)
    h.x.risks = [risk(markPrice="1477.775")]
    assert names(h.tick(2)) == ["nặng"]
    h.x.risks = [risk(markPrice="1509.874")]
    assert h.mins(5) == []
    h.x.risks = [risk(markPrice="1509.875")]
    assert names(h.mins(1)) == ["NEAR_LIQ/hết"]


def test_near_liquidation_on_cross_names_the_whole_wallet(h):
    h.x.margin["marginType"] = "CROSSED"
    h.hold(risk(isolatedWallet="0", markPrice="1480"), orders=[SL])
    n = one([n for n in h.mins(1) if n.kind.startswith("NEAR")])
    assert "Bị thanh lý thì mất khoảng 1.000 USDT, 100 % vốn" in n.body


def test_liquidation_is_compared_with_the_farthest_stop(h):
    h.rich().hold(risk(), orders=[algo(trigger="1530", quantity="0.1"),
                                  algo(trigger="1490", quantity="0.264")])
    n = one(h.mins(2))
    assert "Giá vào 1.550, SL 1.490, giá thanh lý 1.469,75." in n.body


def test_one_limit_stop_among_several_is_named(h):
    h.hold(risk())
    h.mins(2)
    h.x.algos = [algo(trigger="1500", quantity="0.2"),
                 algo("STOP", trigger="1505", quantity="0.164", price="1504")]
    end = one(h.mins(1))
    assert "SL ở 1.500, 1.505, che hết 0,364 ETH." in end.body
    assert "SL là lệnh giới hạn: giá chạy quá nhanh thì có thể không khớp." in end.body


def test_stop_behind_liquidation_and_take_profit_are_not_mixed_up(h):
    h.hold(risk(), orders=[algo("TAKE_PROFIT_MARKET", "1600.00"), algo(trigger="1460")])
    assert content(one(h.mins(2)).body).startswith(
        "Giá vào 1.550, giá hiện tại 1.540.\n"
        "Trên sàn không có SL nào che được lệnh này.\n"
        "SL ở 1.460 nằm sau giá thanh lý: lệnh bị thanh lý trước khi SL kịp chạy.\n"
        "Có chốt lời ở 1.600, nhưng đó không phải SL.\n"
        "Giá thanh lý: 1.469,75.\n")


def test_empty_wallet_makes_no_percentage(h):
    h.x.pay("-1000", "TRANSFER")
    h.hold(risk())
    n = one(h.mins(5))
    assert "Giá đi ngược tới cùng thì mất khoảng 31,35 USDT.\n" in n.body
    h.x.pay("0.5", "TRANSFER")
    h.x.algos = [SL]
    assert "0,5 USDT, 100 % vốn" in one([n for n in h.mins(3) if n.kind == "OPEN_RISK:M"]).body


def test_exactly_at_the_limit_is_within_it(h):
    h.capital = D("31.35") * 50  # thiếu SL: mất hết ký quỹ, đúng 2 %
    h.x.assets[0]["walletBalance"] = "5000"
    h.hold(risk())
    assert "31,35 USDT, 2 % vốn.\n" in one(h.mins(2)).body
    h.x.algos = [SL]
    h.mins(1)
    h.capital = position_loss(h.feed.view().account.positions[0], D(5000), COSTS) * 50
    assert h.mins(5) == []
    h.capital -= D("0.01")
    assert names(h.mins(2)) == ["OPEN_RISK"]


def test_open_risk_is_told_again_at_twice_and_four_times(h):
    h.hold(risk(), orders=[algo(trigger="1497.00")])  # 20,11 USDT
    h.x.risks[0]["liquidationPrice"] = "1300"
    assert names(h.mins(2)) == ["OPEN_RISK"]
    got = []
    for capital in (510, 495, 260, 248, 100):  # 3,9 % · 4,1 % · 7,7 % · 8,1 % · 20 %
        h.capital = D(capital)
        got.append(names(h.mins(2)))
    assert got == [[], ["nặng"], [], ["nặng"], []]


def test_limits_are_the_ones_the_user_typed(h):  # CL-C77, DEC-87
    h.numbers = {"risk_percent": D("3.00")}
    h.hold(risk(), orders=[SL])  # 19,02 USDT
    h.capital = D(700)  # 2,7 %
    assert h.mins(5) == []
    h.capital = D(600)  # 3,2 %
    n = one(h.mins(2))
    assert names([n]) == ["OPEN_RISK"] and "3,2 % vốn. Mức của bạn là 3 %.\n" in n.body
    h.x.algos = []
    n = one([x for x in h.mins(3) if x.kind.startswith("NO_STOP")])
    assert "(mức của bạn là 3 %)" in n.body


@pytest.mark.parametrize("count,rest", [(8, None), (10, "• và 2 lệnh nữa.")])
def test_many_positions_are_cut_short(h, count, rest):
    coins = [f"C{i}USDT" for i in range(count)]
    h.hold(*(risk(c) for c in coins), risk("WINUSDT", markPrice="1700"),
           orders=[*(algo(symbol=c) for c in coins), algo(symbol="WINUSDT", trigger="1650")])
    n = one([n for n in h.mins(2) if n.kind == "OPEN_RISK:M"])
    assert n.body.count("• C") == 8 and "WIN" not in n.body  # SL đã qua giá vào thì không góp
    assert (rest in n.body) if rest else ("lệnh nữa" not in n.body)


def test_funding_cost_uses_the_margin_currency(h):
    h.x.rate = "0.00050000"
    h.hold(risk("ETHUSDC", marginAsset="USDC"), orders=[algo(symbol="ETHUSDC")])
    assert "khoảng 0,29 USDC mỗi kỳ" in one(h.mins(2)).body


def test_unreadable_capital_is_logged_once_each_time(h, caplog):
    def told():
        return sum("không đọc được năm số" in r.getMessage() for r in caplog.records)
    broken = OperationalError("x", {}, Exception())
    h.hold(risk(), orders=[SL])
    h.capital = broken
    h.mins(5)
    assert told() == 1
    h.capital = D(1000)
    h.mins(1)
    h.capital = broken
    h.mins(5)
    assert told() == 2


@pytest.mark.parametrize("value,digits,text", [
    ("0", 1, "0 %"), ("0.05", 1, "chưa tới 0,1 %"), ("0.1", 1, "0,1 %"), ("1.84", 1, "1,8 %"),
    ("0.0004", 3, "chưa tới 0,001 %"), ("0.03", 3, "0,03 %")])
def test_small_percentages_never_read_as_zero(value, digits, text):
    assert texts.percent(D(value), digits) == text


# --- cả ngày, đếm tin (CL-C45) -------------------------------------------------------------------

def test_a_calm_day_with_a_protected_position_has_no_message(h):
    """24 giờ giá đi lên xuống trong khoảng an toàn, mạng chập chờn vài lần."""
    h.rich().hold(risk(), orders=[SL])
    r = random.Random(7)
    for i in range(24 * 12):
        h.x.risks = [risk(markPrice=str(r.randint(1510, 1700)))]
        cut(h, i % 40 == 7)
        assert h.mins(1) == []
        cut(h, False)
        assert h.mins(4) == []


def test_a_bad_night_has_a_bounded_number_of_messages(h):
    """Không SL suốt 8 giờ: một tin nặng, còn lại là tin nhắc không chuông lúc đêm."""
    h.hold(risk())
    got = h.mins(8 * 60)
    assert [n.urgent for n in got].count(True) == 1 and names(got).count("lại") == 31


def test_incident_names_fit_the_database_and_stay_apart():
    seen = set()
    of_position = [k for k in HELD_RULES if not k.startswith("ACCOUNT_")]
    assert all(len(key(k, MAIN)) <= 32 for k in HELD_RULES)
    for k in of_position:
        for env in (MAIN, TEST):
            for s in ("BTCUSDT", "CSOPSAMSUNG2LUSDT", "X" * 40, "X" * 39 + "Y", "币安人生USDT"):
                for side in Side:
                    name = key(k, env, s, side)
                    assert len(name) <= 32
                    seen.add(name)
    assert len(seen) == len(of_position) * 2 * 5 * 2


# --- phép tính tiền, đối chiếu với cách tính viết riêng (CL-C38) ---------------------------------

def position(side=Side.LONG, qty="1", entry="100", margin: str | None = "10", asset="USDT",
             stops=()):
    exits = tuple(ExitOrder(kind=ExitKind.STOP, trigger=D(t), qty=D(q) if q else None,
                            closes_all=q is None, counted=c) for t, q, c in stops)
    return AccountPosition(
        symbol="ETHUSDT", side=side, qty=D(qty), entry=D(entry), mark=D(entry), liquidation=None,
        leverage=10, isolated=margin is not None, margin=D(margin) if margin else None,
        margin_asset=asset, notional=D(qty) * D(entry), unrealized=D(0), protection=Pr.NONE,
        covered=D(0), exits=exits)


@pytest.mark.parametrize("p,loss", [
    # mua 1 coin giá 100, SL 95: thoát ở 94,905; lỗ 5,095 + phí 0,0474525
    (position(stops=[("95", "1", True)]), "5.1424525"),
    # bán: SL 105, thoát ở 105,105; lỗ 5,105 + phí 0,0525525
    (position(Side.SHORT, stops=[("105", "1", True)]), "5.1575525"),
    (position(), "10"), (position(margin=None), "500"),
    (position(stops=[("95", "1", False)]), "10"),  # SL không được tính
    (position(stops=[("80", "1", True)]), "10"),  # không mất quá ký quỹ
    (position(margin=None, stops=[("80", None, True)]), "20.1199600"),
    (position(stops=[("101", "1", True)]), "0"),  # SL đã qua giá vào
    (position(stops=[("95", "0.4", True)]), "8.056981"),  # 2,056981 + 60 % ký quỹ
    (position(stops=[("95", "1", True), ("90", "1", True)]), "5.1424525"),  # SL gần khớp trước
    (position(asset="USDC"), None)])
def test_loss_by_hand(p, loss):
    assert position_loss(p, D(500), COSTS) == (None if loss is None else D(loss))


def slow_loss(p: AccountPosition, wallet: D) -> D:
    """Cách tính thứ hai: bán từng mẩu 1/200 khối lượng theo đường giá đi ngược, cộng tiền thật
    nhận về rồi mới so với tiền bỏ ra. Không dùng công thức nào của chương trình chính."""
    piece, long = p.qty / 200, p.side is Side.LONG
    want = [[e.trigger, 200 if e.closes_all else int(e.qty / piece)] for e in p.exits if e.counted]
    want.sort(reverse=long)
    left, lost = 200, D(0)
    for trigger, pieces in want:
        got = D(0)
        n = min(pieces, left)
        for _ in range(n):
            fill = trigger * (D("0.999") if long else D("1.001"))
            got += ((fill - p.entry) if long else (p.entry - fill)) * piece
            got -= fill * piece * D("0.0005")
        lost += -got if got < 0 else D(0)
        left -= n
    if p.isolated:
        return min(lost + p.margin * left / 200, p.margin)
    return max(lost, wallet) if left else lost


def test_loss_matches_the_second_program():
    r = random.Random(20261224)
    for _ in range(3000):
        side, entry = r.choice(list(Side)), D(r.randint(10, 90000)) / 10
        qty = D(200) * r.randint(1, 500) / 1000
        stops = []
        for _ in range(r.randint(0, 4)):
            near = entry * D(r.randint(850, 1150)) / 1000
            q = None if r.random() < 0.15 else str(qty / 200 * r.randint(1, 260))
            stops.append((str(near), q, r.random() < 0.85))
        p = position(side, str(qty), str(entry), None if r.random() < 0.3 else
                     str(qty * entry / r.randint(1, 30)), stops=stops)
        mine, other = position_loss(p, D(5000), COSTS), slow_loss(p, D(5000))
        assert abs(mine - other) <= D("0.000001") * max(D(1), other), p


def test_total_open_risk():
    def snap(*ps, wallet="1000"):
        return AccountSnapshot(env=MAIN, read_at=datetime(2026, 12, 24, tzinfo=UTC),
                               wallet=D(wallet), available=D(0), unrealized=D(0), hedge_mode=False,
                               multi_assets=False, positions=ps)
    ok = position(stops=[("95", "1", True)]).model_copy(update={"protection": Pr.FULL})
    r = open_risk(snap(ok, position(), position(asset="USDC")), COSTS)
    assert (r.total, r.protected) == (D("15.1424525"), D("5.1424525"))
    assert r.partial and len(r.parts) == 2
    # Hai lệnh ký quỹ chung không thể mất hơn số dư ví; ví âm thì không thành rủi ro âm.
    assert open_risk(snap(position(margin=None), position(margin=None)), COSTS).total == 1000
    assert open_risk(snap(position(), wallet="-3"), COSTS).total == 0


# --- mức lỗ ngày, tuần (MAN-05, CL-C58, CL-C59) ---------------------------------------------------
# ``h`` bắt đầu 12:04 giờ VN thứ Tư 23/12; vốn 1.000: mức ngày 50, mức tuần 100.


def test_daily_limit_is_told_at_once(h):
    h.hold(risk(), orders=[SL])
    h.mins(5)
    h.x.pay("-51")
    h.x.pay("-1.2", "COMMISSION")
    n = one(h.tick())
    assert n.urgent and n.kind == "LOSS_DAY:M"
    assert n.body == (
        "🚨 CHẠM MỨC LỖ NGÀY\n\n"
        "Hôm nay đã lỗ 52,2 USDT, 5,3 % vốn. Mức của bạn là 5 %, tức 50 USDT.\n"
        "Trong đó phí giao dịch 1,2 USDT.\n"
        "Đang giữ: ETH (LONG). Các lệnh này còn có thể mất khoảng 19,02 USDT.\n"
        "Ngày mới bắt đầu lúc 07:00 24/12. Theo luật bạn đặt ra thì không vào lệnh mới trước lúc "
        "đó.\n"
        "Bot không khóa được tài khoản của bạn.\n\n🕒 12:09 · 23/12/2026 · Tài khoản thật")


def test_limit_is_repeated_only_while_something_is_open(h):
    h.rich().hold(risk(), orders=[SL])
    h.mins(5)
    h.x.pay("-5100")
    assert names(h.tick(2)) == ["LOSS_DAY"]
    assert names(h.mins(46)) == ["lại"] * 3
    h.hold()
    assert h.mins(120) == []  # không còn lệnh: không lỗ thêm được
    h.hold(risk(), orders=[SL])  # vào lệnh mới dù đã chạm mức
    assert "lại" in names(h.mins(16))


def test_winning_it_back_does_not_end_the_day(h):
    h.x.pay("-60")
    one(h.mins(1))
    h.x.pay("80")
    assert h.mins(60) == []
    h.hold(risk(), orders=[SL])
    again = next(n for n in h.mins(20) if n.body[0] == "🔁")
    assert "Hôm nay đã lỗ 60 USDT, 6 % vốn." in again.body
    assert "Đó là lúc lỗ nhiều nhất. Giờ còn lãi 20 USDT" in again.body
    assert "phí" not in again.body


def test_cheaper_bnb_does_not_undo_a_limit_already_reached(h):
    h.x.prices["BNBUSDT"] = "600"
    h.x.pay("-0.1", "COMMISSION", asset="BNB")
    assert names(h.mins(5)) == ["LOSS_DAY"]
    h.x.prices["BNBUSDT"] = "300"
    got = h.mins(30)
    assert h.held._src.ledger().book.day.fees == -30 and "LOSS_DAY/hết" not in names(got)
    assert "LOSS_DAY/hết" in names(h.long(h.now.replace(day=24, hour=0, minute=0)) + h.mins(5))


def test_a_much_bigger_loss_is_told_again(h):
    h.x.pay("-50")
    assert names(h.mins(5)) == ["LOSS_DAY"]
    h.x.pay("-24.99")
    assert "nặng" not in names(h.mins(5))
    h.x.pay("-0.01")
    assert "nặng" in names(h.mins(2))
    # Gấp đôi mức (cả tuần cũng chạm lúc này nên chỉ nhìn tin của ngày).
    h.x.pay("-24.99")
    assert "nặng" not in names(h.mins(5))
    h.x.pay("-0.01")
    assert any("CHẠM MỨC LỖ NGÀY (CẬP NHẬT)" in n.body for n in h.mins(2))


def test_the_next_morning_ends_it_with_one_message(h):
    h.x.pay("-45")
    assert names(h.mins(5)) == ["NEAR_DAY"]
    h.x.pay("-7")
    assert names(h.mins(5)) == ["LOSS_DAY"]
    out = sent(h.long(h.now.replace(day=24, hour=0, minute=0))) + sent(h.mins(30))
    n = one([n for n in out if n.closes])
    assert n.title == "✅ SANG NGÀY MỚI, MỨC LỖ NGÀY TÍNH LẠI" and f"{n.at:%H:%M}" == "00:00"
    assert "Hôm nay chưa lãi, chưa lỗ. Mức lỗ là 47,4 USDT." in n.body


def test_weekly_limit_lasts_until_monday(h):
    h.x.pay("-60", at=h.now - 30 * H)
    h.x.pay("-46", at=h.now)
    got = h.mins(5)
    week = next(n for n in got if n.kind == "LOSS_WEEK:M")
    assert week.urgent and "Tuần này đã lỗ 106 USDT, 10,6 % vốn." in week.body
    assert "Tuần mới bắt đầu lúc 07:00 28/12." in week.body
    monday = h.now.replace(day=28, hour=0, minute=0)
    out = sent(h.long(monday)) + sent(h.mins(5))
    end = one([n for n in out if n.kind == "LOSS_WEEK:M" and n.closes])
    assert end.at.strftime("%d %H:%M") == "28 00:00"


@pytest.mark.parametrize("realized,floating,told", [
    ("-39.99", "0", False), ("-40", "0", True), ("-20", "-19.99", False), ("-20", "-20", True),
    ("0", "-40", True), ("30", "-60", False), ("30", "-70", True)])
def test_near_the_limit_counts_floating_losses(h, realized, floating, told):
    if D(realized):
        h.x.pay(realized)
    h.hold(risk(unRealizedProfit=floating), orders=[SL])
    got = [n for n in h.mins(5) if n.kind == "NEAR_DAY:M"]
    assert len(got) == told
    if told:
        assert not got[0].urgent


def test_near_message_and_going_past_it(h):
    h.x.pay("-20")
    h.hold(risk(unRealizedProfit="-21.5"), orders=[SL])
    n = one([n for n in h.mins(5) if n.kind == "NEAR_DAY:M"])
    assert ("⚠️ GẦN CHẠM MỨC LỖ NGÀY\n\n"
            "Hôm nay lỗ 20 USDT, các lệnh đang mở treo lỗ 21,5 USDT.\n"
            "Cộng lại là 83 % của mức lỗ 5 % (50 USDT).\n"
            "Còn 8,5 USDT là chạm mức.\n") in n.body
    h.x.risks = [risk(unRealizedProfit="-29.99")]
    assert "nặng" not in names(h.mins(2))
    h.x.risks = [risk(unRealizedProfit="-30")]
    worse = one([n for n in h.mins(2) if n.body.startswith("⚠️ GẦN CHẠM MỨC LỖ NGÀY (CẬP")])
    assert "Các lệnh đang treo lỗ mà đóng ở giá này là chạm mức." in worse.body


@pytest.mark.parametrize("loss,left", [("-45", "5"), ("-49.505", "0,49")])
def test_near_with_nothing_open(h, loss, left):
    h.x.pay(loss)
    n = one(h.mins(5))
    assert f"Hôm nay lỗ {texts.money(-D(loss))} USDT.\nCộng lại là" in n.body
    assert f"Còn {left} USDT là chạm mức." in n.body


def test_empty_wallet_does_not_break_the_other_alarms(h):
    h.x.pay("-1000", "TRANSFER", at=h.now)
    h.hold(risk())
    got = names(h.mins(5))
    assert "NO_STOP" in got and not {"NEAR_DAY", "NEAR_WEEK", "LOSS_DAY", "LOSS_WEEK"} & set(got)
    h.x.pay("-5")  # không còn vốn: mức là 0, lỗ đồng nào cũng là quá mức
    n = next(n for n in h.mins(5) if n.kind == "LOSS_DAY:M")
    assert "Hôm nay đã lỗ 5 USDT. Mức của bạn là 5 %, tức 0 USDT." in n.body


def test_near_ends_only_well_below(h):
    h.hold(risk(unRealizedProfit="-41"), orders=[SL])
    h.mins(5)

    def ends(floating):
        h.x.risks = [risk(unRealizedProfit=floating)]
        return [n.title for n in h.mins(5) if n.closes and n.kind == "NEAR_DAY:M"]
    assert ends("-39") == ends("-35") == []
    assert ends("-34.9") == ["✅ LỖ NGÀY ĐÃ XA MỨC HƠN"]


def test_reached_limit_silences_the_near_one(h):
    h.x.pay("-60")
    h.hold(risk(unRealizedProfit="-10"), orders=[SL])
    assert "NEAR_DAY" not in names(h.mins(30))


def test_missing_history_for_a_quarter_of_an_hour(h):
    h.mins(1)
    h.x.pay("-60", row=False)
    assert h.mins(14) == []
    n = one(h.mins(2))
    assert not n.urgent and n.body.startswith(
        "⚠️ BOT CHƯA CHẮC BẠN ĐÃ LỖ BAO NHIÊU\n\n"
        "Số dư đổi thêm -60 USDT mà lịch sử của Binance chưa có dòng nào giải thích.\n")
    h.x.pay("-60", at=h.now, wallet=False)
    assert names(h.mins(5)) == ["LOSS_DAY", "NO_LEDGER/hết"]


def test_unreadable_history_does_not_close_or_hide_anything(h):
    h.hold(risk())
    h.x.pay("-60")
    assert sorted(names(h.mins(2))) == ["LOSS_DAY", "NO_STOP"]
    h.x.answers["/fapi/v1/income"] = httpx.Response(500, json={"code": -1000, "msg": "x"})
    got = h.mins(60) + h.long(h.now + 19 * H)  # qua cả 7 giờ sáng
    assert not [n for n in got if n.closes]
    assert "NO_LEDGER" in names(got)
    assert "Không kết nối được Binance." in next(n for n in got if n.kind == "NO_LEDGER:M").body
    h.x.answers.clear()
    assert "LOSS_DAY/hết" in names(h.mins(10))


def test_too_much_history_is_not_called_too_many_positions(h):
    h.x.incomes = [income("-0.0001", "COMMISSION", h.now - 2 * H + timedelta(seconds=i), tranId=i)
                   for i in range(5100)]
    n = one(h.mins(30))
    assert n.kind == "NO_LEDGER:M" and "hơn 5.000 dòng lãi lỗ" in n.body


def test_incomplete_history_may_warn_but_never_reassure(h):
    h.x.pay("-60")
    one(h.mins(2))
    h.x.pay("1", "LOAI_LA")
    assert not [n for n in h.long(h.now + 20 * H) if n.closes]


def test_ledger_crash_keeps_the_stop_alarm(h, caplog):
    def boom():
        raise RuntimeError("x")
    h.held._src = replace(h.held._src, ledger=boom)
    h.hold(risk())
    assert names(h.mins(5)) == ["NO_STOP"]
    assert [x.getMessage() for x in caplog.records].count("không tính được sổ lãi lỗ") == 1


def test_without_a_profile_the_wallet_is_the_capital(h):
    h.capital = None
    h.x.pay("-50")
    assert "5 % vốn" in one(h.mins(2)).body


def test_money_words():
    assert [texts.signed(D(x)) for x in ("0.5", "0", "-0.5")] == ["+0,5", "0", "-0,5"]
    assert [texts.result(D(x)) for x in ("0.5", "0", "-0.5")] \
        == ["lãi 0,5 USDT", "chưa lãi, chưa lỗ", "lỗ 0,5 USDT"]


def test_deposits_make_no_noise(h):
    h.x.pay("500", "TRANSFER")
    h.mins(5)
    h.x.pay("-700", "TRANSFER")
    assert h.mins(60) == []


# --- nối vào app thật ----------------------------------------------------------------------------

class LiveExchange(Exchange):
    now = property(lambda self: utcnow(), lambda self, _: None)


def test_missing_stop_reaches_telegram_through_the_real_app(db, cfg, monkeypatch):  # noqa: F811
    for mod, name, value in ((watch, "TICK", 0.05), (feed_mod, "EVERY", 0.05),
                             (feed_mod, "WEIGHT_PER_MINUTE", 10 ** 6),  # sàn giả: không phải giãn
                             (held_mod, "SETTLE", timedelta(seconds=0.2))):
        monkeypatch.setattr(mod, name, value)
    x = LiveExchange()
    x.risks, x.funding_due = [risk()], utcnow() + H
    ends = SimpleNamespace(start=lambda: None, stop=lambda: None, views=lambda s: [],
                           ends_at=lambda env, s: (env is TEST, utcnow() + 90 * H))
    RiskProfileStore(db).save(  # DEC-87: mức nêu trong tin là số người dùng vừa nhập
        RiskSettings(paper_capital=D(1000), risk_percent=D("0.7"), max_leverage=50,
                     daily_loss_percent=D(30), weekly_loss_percent=D(70)),
        after=0, at=utcnow(), actor="user")
    with fake_telegram() as tg:
        app = create_app(db, cfg, binance_env=TEST, disk_paths=(), telegram=sender(db, tg.url),
                         account=x.feed(), rules_feed=ends)
        with TestClient(app, base_url=URL):
            assert wait_for(lambda: any("LỆNH THIẾU SL · ETH (LONG)" in t for t in tg.texts), 30)
            assert wait_for(lambda: any("CẶP ĐANG GIỮ SẮP BỊ GỠ" in t for t in tg.texts), 30)
            x.algos = [SL]
            assert wait_for(lambda: any("LỆNH ĐÃ CÓ ĐỦ SL" in t for t in tg.texts), 30)
    got = next(g for g in tg.got if "LỆNH THIẾU SL" in g["text"])
    assert got["disable_notification"] is False and got["text"].endswith("Tài khoản thử")
    assert "(mức của bạn là 0,7 %)" in got["text"]
