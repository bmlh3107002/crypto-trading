"""NTF-02 (case 8-C11 … 8-C15): luồng cảnh báo hệ thống. Telegram là máy chủ giả."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from binance_gateway.ratelimit import RateGuard
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, insert, select
from sqlalchemy.exc import OperationalError

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import (
    BinanceEnv,
    EconomicEvent,
    OfficialSource,
    SafetyState,
    SourceStatus,
    TradingMode,
)
from crypto_trading.common.time import utcnow
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.config.telegram import CHAT_VAR, TOKEN_VAR, TelegramSetup, load_telegram
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.ingestion.rules_feed import RulesView
from crypto_trading.notify import texts, watch
from crypto_trading.notify.notice import Notice
from crypto_trading.notify.sender import SenderState, TelegramSender
from crypto_trading.notify.telegram import TelegramClient
from crypto_trading.notify.watch import RULES, AlertWatcher, Sources
from crypto_trading.ops.backup_status import BackupInfo
from crypto_trading.ops.clock import ClockSnapshot
from crypto_trading.ops.disk import DiskUsage
from crypto_trading.ops.key_monitor import KeyCheckSnapshot
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.safety.break_glass import halt as break_glass
from crypto_trading.safety.entry_gate import BlockReason, EntryBlock
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.alerts import AlertFacts
from crypto_trading.storage.block_log import START, BlockLogStore, LogRow
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.market_facts import RulesStore
from crypto_trading.storage.notices import NoticeStore
from crypto_trading.storage.official import CheckStore
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import event_log, notices
from tests.telegram_server import CHAT, TOKEN, fake_telegram
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_market_facts import BTC, MAIN, TEST, rules
from tests.wording import content

ETH = "ETHUSDT"
R = BlockReason
SEC, MIN, H = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)
T0 = datetime(2026, 12, 23, 5, 0, tzinfo=UTC)  # 12:00 giờ VN
STEP = timedelta(seconds=watch.TICK)
OK, STALE, INVALID = SourceStatus.HEALTHY, SourceStatus.STALE, SourceStatus.INVALID
CLOCK_OK = ClockSnapshot("OK", 0.1, 5, T0, "OK", 20, 40, T0, 1000)


class MemStore:
    """Hàng đợi trong bộ nhớ, cho các test không cần DB thật (nhanh hơn nhiều lần)."""

    def __init__(self):
        self.all = []

    def add(self, new):
        self.all += new

    def last_at(self, kind):
        return next((n.at for n in reversed(self.all) if n.kind == kind), None)

    def known(self, ids):
        return {n.notice_id for n in self.all} & set(ids)

    def opened_since(self, since, *, exclude):
        got = [n for n in self.all if n.at >= since and n.closes is None
               and n.kind.partition(":")[0] not in exclude]
        return len(got), sum(n.urgent for n in got)

    def still_open(self, bases):
        over = {n.closes for n in self.all}
        return [n for n in self.all if n.closes is None and n.kind.partition(":")[0] in bases
                and n.notice_id not in over]


NO_FACTS = SimpleNamespace(
    safety_mark=lambda at: 0, rules_mark=lambda at: 0, safety_after=lambda seq: [],
    rules_after=lambda seq: [], starts=lambda a, b: [], last_trace=lambda at: None)


class Rig:
    """Mọi nguồn đều khỏe; test đổi từng cái. ``repo`` = ``None``: không dùng DB."""

    def __init__(self, repo):
        self.repo, self.now = repo, T0
        self.blocks: list[EntryBlock] | Exception = []
        self.views = {(e, s): RulesView(e, s, OK, None, T0, T0, rules(e, s))
                      for e in (MAIN, TEST) for s in (BTC, ETH)}
        self.guards = [RateGuard(lambda: self.now) for _ in range(2)]
        for g in self.guards:
            g.after_response(200, {})
        self.key = SimpleNamespace(snapshot=KeyCheckSnapshot("NOT_APPLICABLE"))
        self.clock = SimpleNamespace(snapshot=CLOCK_OK)
        self.backup = BackupInfo("OK", T0 - H, "a.dump", 3, 24)
        self.disks = [DiskUsage("docker", "OK", 41.0, 100.0)]
        self.stuck: set[str] = set()
        self.jobs = SimpleNamespace(error=None, stuck=lambda: self.stuck, handlers=[
            SimpleNamespace(job_type=t) for t in ("TECHNICAL", "NEWS")])
        self.scanner = SimpleNamespace(error=None, scanned_at=None)
        self.scanning = True
        self.recorder = SimpleNamespace(unsaved=0)
        self.queue: list = []
        self.safety = SafetySupervisor(repo, "safety-1", clock=lambda: self.now)
        self.store = NoticeStore(repo) if repo else MemStore()
        self.boot()

    def boot(self):
        """Backend (khởi động lại): luồng cảnh báo mới, DB giữ nguyên."""
        jobs = JobLogStore(self.repo) if self.repo else SimpleNamespace(recent=lambda **k: [])
        src = Sources(
            SimpleNamespace(blocks=self._blocks),
            SimpleNamespace(views=lambda s: [v for (_, x), v in self.views.items() if x == s]),
            self.guards, self.key, self.clock, lambda: self.backup, lambda: self.disks,
            self.jobs, jobs, self.scanner, self.recorder, (BTC, ETH))
        self.w = AlertWatcher(src, AlertFacts(self.repo) if self.repo else NO_FACTS, self.store,
                              self, TEST, clock=lambda: self.now)

    def _blocks(self):
        if isinstance(self.blocks, Exception):
            raise self.blocks
        return self.blocks

    def put(self, new):
        for n in new:
            content(n.body)  # mọi tin của mọi test: đúng khung, không chữ kỹ thuật
            # Tin nặng là 🚨, hoặc ✅ khi báo đã hết; 🚨 không bao giờ là tin nhẹ.
            marks = ("🚨✅🔔" if n.closes else "🚨✅") if n.urgent else "⚠✅🔔📋📅💡🔁"
            assert n.body[0] in marks, n.body
        self.queue += new
        self.store.add(new)

    def tick(self, n=1):
        """``n`` nhịp; trả các tin mới."""
        out = []
        for _ in range(n):
            self.now += STEP
            if self.scanning:
                self.scanner.scanned_at = self.now
            out += self.w.run_once()
        return out

    def mins(self, m):
        return self.tick(round(m * 6))

    def ready(self):
        """Qua tin chào và thời gian làm nóng."""
        assert [n.kind for n in self.mins(4)] == ["HELLO"]
        return self


@pytest.fixture
def db(pg_url):
    """Khác ``pg_repo``: dùng lại kết nối. Hàng nghìn nhịp mà mỗi truy vấn mở một kết nối mới thì
    nghẽn cổng của DB test."""
    repo = SqlRepository(create_engine(pg_url, pool_size=2))
    yield repo
    repo.engine.dispose()


@pytest.fixture
def rig(db):
    return Rig(db).ready()


@pytest.fixture
def mem():
    return Rig(None).ready()


def kinds(new):
    return [n.kind + ("/hết" if n.closes else "") for n in new]


def one(new):
    assert len(new) == 1, kinds(new)
    return new[0]


# --- sự cố: mở, hết, chập chờn (8-C11, 8-C12) ----------------------------------------------------

STALE_BOTH = [EntryBlock(R.PRICE_STALE, BTC), EntryBlock(R.PRICE_STALE, ETH)]


def test_data_loss_one_message_each_way(mem):
    mem.blocks = [*STALE_BOTH, EntryBlock(R.CANDLES_BAD, ETH)]
    assert mem.tick(11) == []
    n = one(mem.tick())
    assert (n.kind, n.urgent, n.closes) == ("DATA_LOST", False, None)
    assert n.body == ("⚠️ MẤT DỮ LIỆU GIÁ · BTC, ETH\n\n"
                      "Giá đứng yên: BTC, ETH.\nBiểu đồ giá bị trễ hoặc thiếu: ETH.\n"
                      "⛔ Bot tạm không mở lệnh mới với các cặp này.\n"
                      "Bắt đầu từ 12:04.\n\n🕒 12:06 · 23/12/2026 · Testnet")
    assert mem.mins(60) == []  # vẫn hỏng: không nhắc lại
    mem.blocks = []
    assert mem.tick(29) == []
    end = one(mem.tick())
    assert end.closes == n.notice_id and not end.urgent
    assert end.body == ("✅ CÓ LẠI DỮ LIỆU GIÁ · BTC, ETH\n\nBị từ 12:04 tới 13:06.\n\n"
                        "🕒 13:11 · 23/12/2026 · Testnet")
    assert mem.mins(60) == []


def test_short_drop_is_silent_and_flapping_is_counted(mem):
    mem.blocks = STALE_BOTH
    assert mem.tick(11) == []
    mem.blocks = []
    assert mem.tick() == []
    mem.blocks = STALE_BOTH
    assert mem.tick(11) == []  # đếm lại từ đầu
    assert kinds(mem.tick()) == ["DATA_LOST"]
    for _ in range(2):
        mem.blocks = []
        assert mem.tick(29) == []
        mem.blocks = STALE_BOTH
        assert mem.tick() == []
    mem.blocks = []
    assert "chập chờn 3 lần." in one(mem.tick(30)).body


def test_relapse_is_reported_but_closes_slowly(mem):
    """Vừa báo hết đã bị lại: phải báo (im lặng thì người dùng tưởng còn tốt), nhưng chỉ báo hết khi
    tốt liền 30 phút."""
    def loss():
        mem.blocks = STALE_BOTH
        got = mem.tick(12)
        mem.blocks = []
        return got
    loss()
    assert kinds(mem.tick(30)) == ["DATA_LOST/hết"]
    assert one(loss()).title == "⚠️ MẤT DỮ LIỆU GIÁ (LẦN NỮA) · BTC, ETH"
    assert mem.tick(179) == [] and kinds(mem.tick()) == ["DATA_LOST/hết"]
    mem.mins(31)
    assert one(loss()).title == "⚠️ MẤT DỮ LIỆU GIÁ · BTC, ETH"
    assert kinds(mem.tick(30)) == ["DATA_LOST/hết"]


def test_normal_blocks_are_not_incidents(mem):
    mem.blocks = [EntryBlock(R.CALENDAR_HIGH, event=EconomicEvent.CPI),
                  EntryBlock(R.CALENDAR_MEDIUM, event=EconomicEvent.GDP),
                  EntryBlock(R.CALENDAR_WHOLE_DAY, event=EconomicEvent.NFP),
                  EntryBlock(R.FED_UNSCHEDULED), EntryBlock(R.SPREAD_WIDE, BTC),
                  EntryBlock(R.FUNDING_HIGH, BTC)]
    assert mem.mins(45) == []


def test_every_abnormal_block_reason_is_covered(mem):
    """Lý do chặn mới thêm sau này phải được xếp loại: sự cố hay bình thường."""
    normal = {"CALENDAR_HIGH", "CALENDAR_MEDIUM", "CALENDAR_WHOLE_DAY", "FED_UNSCHEDULED",
              "SPREAD_WIDE", "FUNDING_HIGH", "VOLATILITY", "VOLATILITY_UNKNOWN"}
    for reason in (r for r in R if r.value not in normal):
        mem.blocks = [EntryBlock(reason, None if "UNKNOWN" in reason or reason is R.GATE_ERROR
                                 or reason is R.MAINTENANCE else BTC,
                                 event=EconomicEvent.CPI if reason is R.CALENDAR_UNKNOWN else None)]
        if reason is R.DELIST:
            continue  # đọc từ bộ lọc sàn, có test riêng
        assert len(mem.tick(180 if reason.value in ("CALENDAR_UNKNOWN", "FED_NEWS_UNKNOWN")
                            else 12)) == 1, reason
        mem.w._tracks.clear()


# --- không xét được thì giữ nguyên ----------------------------------------------------------------

def test_unknown_is_never_good_news(mem):
    mem.blocks = STALE_BOTH
    assert kinds(mem.tick(12)) == ["DATA_LOST"]
    mem.blocks = [EntryBlock(R.GATE_ERROR)]
    assert kinds(mem.mins(40)) == ["DB_ERROR"]  # không có tin "có lại dữ liệu"
    mem.blocks = []
    assert sorted(kinds(mem.tick(30))) == ["DATA_LOST/hết", "DB_ERROR/hết"]


def test_known_cause_hides_the_data_loss_message(mem):
    mem.blocks = [EntryBlock(R.MAINTENANCE), *STALE_BOTH]
    assert kinds(mem.mins(30)) == ["MAINTENANCE"]
    mem.blocks = [EntryBlock(R.MAINTENANCE_UNKNOWN)]
    assert kinds(mem.mins(10)) == ["DATA_LOST"]  # không biết còn bảo trì hay không: chưa nói là hết
    mem.blocks = []
    assert sorted(kinds(mem.mins(10))) == ["DATA_LOST/hết", "MAINTENANCE/hết"]
    mem.guards[0].after_response(418, {})
    mem.blocks = STALE_BOTH
    assert kinds(mem.mins(30)) == ["IP_BANNED"]


def test_warm_up_after_start():
    rig = Rig(None)
    rig.blocks = STALE_BOTH
    assert kinds(rig.tick(18 + 11)) == ["HELLO"]
    assert kinds(rig.tick()) == ["DATA_LOST"]


# --- máy ngủ, tắt lâu, khởi động lại liên tục (8-C13) --------------------------------------------

def test_sleep_is_not_an_outage(mem):
    mem.blocks = STALE_BOTH
    mem.tick(11)
    mem.now += 50 * MIN
    assert mem.tick(6) == []  # vừa dậy, giá chưa về
    mem.blocks = []
    n = one(mem.tick(12))
    assert n.kind == "SLEPT" and not n.urgent
    assert "Bot đứng từ 12:05 tới 12:56, 50 phút." in n.body
    assert mem.mins(60) == []


def test_after_waking_everything_is_counted_afresh(mem):
    mem.blocks = STALE_BOTH
    mem.tick(11)
    mem.now += H
    # Vừa dậy: 3 phút nạp lại giá, rồi đủ 2 phút mất giá mới báo.
    assert kinds(mem.tick(29)) == ["SLEPT"] and kinds(mem.tick()) == ["DATA_LOST"]
    for _ in range(2):
        mem.guards[0].after_response(429, {})
    mem.tick(29)
    mem.now += H
    assert "RATE_LIMITED" not in kinds(mem.tick(29)) and "RATE_LIMITED" in kinds(mem.tick())


def test_many_naps_make_one_message(mem):
    for _ in range(4):
        mem.now += 15 * MIN
        assert mem.tick(3) == []
    n = one(mem.tick(12))
    assert "4 quãng, tổng 1 giờ" in n.body and mem.mins(20) == []
    # Vừa báo xong lại chợp mắt: gộp tới khi chạy ổn 15 phút.
    for _ in range(2):
        mem.now += 20 * MIN
        assert mem.mins(14) == []
    n = one(mem.mins(2))
    assert "2 quãng, tổng 40 phút" in n.body
    mem.mins(121)
    mem.now += 20 * MIN
    assert kinds(mem.mins(3)) == ["SLEPT"]


def test_down_for_a_while(rig):
    CheckStore(rig.repo).write(OfficialSource.FED_NEWS, rig.now, None, False)
    last = rig.now
    rig.now += 4 * MIN
    rig.boot()
    assert rig.mins(1) == []  # tắt chưa tới 5 phút
    rig.now = last + 7 * H + 40 * MIN
    rig.boot()
    n = one(rig.mins(5))
    assert n.kind == "DOWN"
    assert "App không chạy từ khoảng 12:04 tới 19:44 (7 giờ 40 phút)." in n.body


def test_restart_loop_is_one_incident(rig):
    log, seen, at = BlockLogStore(rig.repo), [], []
    for i in range(8):
        log.write([LogRow(f"eb_{i}", rig.now, START)])
        rig.now += MIN
        rig.boot()
        got = rig.tick(2)
        seen, at = seen + got, at + [i] * len(got)
    # Hai lần khởi động trong nhật ký cộng với chính lần này.
    assert kinds(seen) == ["RESTART_LOOP"] and at == [1]
    assert "3 lần trong 30 phút" in seen[0].body
    assert rig.mins(59) == []
    CheckStore(rig.repo).write(OfficialSource.FED_NEWS, rig.now - MIN, None, False)
    rig.boot()
    assert rig.mins(59) == []
    assert kinds(rig.mins(30)) == ["RESTART_LOOP/hết"]


def test_restart_keeps_open_incidents_and_never_repeats(rig):
    rig.disks = [DiskUsage("docker", "WARN", 91.0, 9.5)]
    n = one(rig.tick(2))
    assert n.kind == "DISK_WARN:docker" and "đã dùng 91 %, còn 9,5 GB" in n.body
    rig.safety.halt("KILL_SWITCH", trigger_source="dashboard", actor="user")
    assert kinds(rig.tick()) == ["SAFETY"]
    rig.boot()
    assert rig.mins(30) == []  # vẫn đầy, vẫn HALTED: đã báo rồi
    rig.boot()
    rig.disks = [DiskUsage("docker", "OK", 60.0, 40.0)]
    end = one(rig.mins(5))
    assert end.closes == n.notice_id
    assert "Đã báo lúc 12:04, hết trong lúc app tắt." in end.body
    rig.boot()
    rig.disks = [DiskUsage("docker", "WARN", 91.0, 9.5)]
    again = one(rig.tick(2))  # sự cố cũ đã đóng: lần này là sự cố mới
    assert again.notice_id != n.notice_id and again.closes is None


# --- Safety (8-C11) ------------------------------------------------------------------------------

def test_first_run_starts_from_now(db):
    s = SafetySupervisor(db, "safety-1", clock=lambda: T0 - 7 * 24 * H)
    s.halt("KILL_SWITCH", trigger_source="dashboard", actor="user")
    rig = Rig(db)
    n = one(rig.tick())
    assert n.kind == "HELLO" and not n.urgent
    assert "🤖 Bot: đang dừng khẩn từ 12:00 16/12, lý do: nút Dừng khẩn trên Dashboard được bấm." \
        in n.body


def test_safety_changes(rig):
    dash = {"trigger_source": "dashboard", "actor": "user"}
    rig.safety.resume("USER_RESUME", **dash)
    n = one(rig.tick())
    # Chưa từng ghi lúc vào PAUSED nên không nói bao lâu.
    assert not n.urgent and "Bot được mở lại sau khi tạm dừng.\n" in n.body
    rig.safety.halt("IP_BANNED", trigger_source="binance-gateway", actor="system")
    n = one(rig.tick())
    assert n.urgent and n.body == (
        "🚨 BOT ĐÃ DỪNG KHẨN\n\nLý do: Binance tạm cấm bot truy cập.\n"
        "⛔ Bot tạm không mở lệnh mới.\n"
        "👉 Muốn chạy lại: vào Dashboard bấm Mở lại, cần nhập mật khẩu.\n\n"
        "🕒 12:04 · 23/12/2026 · Testnet")
    rig.now += 23 * MIN - STEP
    rig.safety.resume("USER_RESUME", reauthenticated=True, **dash)
    rig.now -= 20 * MIN  # tránh bị coi là máy ngủ
    n = one(rig.tick())
    assert n.urgent and "Bot được mở lại sau khi dừng khẩn 23 phút." in n.body
    assert "Không phải bạn mở? Vào Dashboard bấm Dừng khẩn ngay." in n.body
    rig.safety.pause("USER_PAUSE", **dash)
    n = one(rig.tick())
    assert not n.urgent and n.title == "⚠️ BOT TẠM DỪNG"


def test_break_glass_while_backend_is_down_is_reported(db):
    """Lệnh dừng khẩn ghi thẳng vào DB lúc backend tắt: bật lại phải báo, kể cả chỉ có tin chào."""
    rig = Rig(db)
    rig.now = utcnow() - 10 * MIN  # lệnh dừng khẩn dùng giờ thật
    rig.boot()
    rig.ready()
    break_glass(rig.repo, "BREAK_GLASS_THU_MAY")
    got = rig.repo.last_safety()
    rig.now = got.at + MIN
    rig.boot()
    n = next(n for n in rig.tick() if n.kind == "SAFETY")
    assert n.urgent and "Lý do: lệnh dừng khẩn được chạy trên máy." in n.body
    assert n.at == got.at


def test_many_changes_between_two_ticks_all_arrive(rig):
    kw = {"trigger_source": "dashboard", "actor": "user"}
    rig.safety.halt("KILL_SWITCH", **kw)
    rig.safety.resume("USER_RESUME", reauthenticated=True, **kw)
    rig.safety.halt("KILL_SWITCH", **kw)
    got = rig.tick()
    assert [n.title for n in got] == ["🚨 BOT ĐÃ DỪNG KHẨN", "✅ BOT HOẠT ĐỘNG LẠI",
                                      "🚨 BOT ĐÃ DỪNG KHẨN"]
    assert len({n.notice_id for n in got}) == 3


# --- Binance: 418, 429, bộ lọc, gỡ cặp ------------------------------------------------------------

def test_418_while_already_halted(rig):
    """Đang HALTED sẵn thì 418 không sinh dòng Safety nào: phải đọc thẳng từ guard."""
    rig.safety.halt("KILL_SWITCH", trigger_source="dashboard", actor="user")
    rig.tick()
    rig.guards[1].after_response(418, {})
    rig.safety.halt("IP_BANNED", trigger_source="binance-gateway", actor="system")
    n = one(rig.tick())
    assert n.kind == "IP_BANNED" and n.urgent
    # Khởi động lại: guard mới tinh, chưa hỏi Binance câu nào → chưa được nói là hết.
    rig.guards = [RateGuard(lambda: rig.now) for _ in range(2)]
    rig.boot()
    assert rig.mins(30) == []
    for g in rig.guards:
        g.after_response(200, {})
    end = one(rig.mins(5))
    assert end.closes == n.notice_id and end.urgent
    assert "Bot không tự mở lại." in end.body


def test_429_only_when_it_lasts(mem):
    g = mem.guards[0]
    g.after_response(429, {})
    assert mem.mins(4) == []
    g.after_response(200, {})
    assert mem.tick() == []
    for _ in range(2):
        g.after_response(429, {})
    assert mem.tick(29) == [] and kinds(mem.tick()) == ["RATE_LIMITED"]
    g.after_response(200, {})
    assert kinds(mem.mins(5)) == ["RATE_LIMITED/hết"]


def test_rules_change_says_what_changed(rig):
    store = RulesStore(rig.repo)
    store.save(TEST, rules(TEST), rig.now)
    store.save(TEST, rules(TEST, ETH), rig.now)
    assert rig.tick() == []  # bản đầu tiên của mỗi cặp, không phải là đổi
    new = rules(TEST).model_copy(update={
        "tick_size": Decimal("0.50"), "min_notional": Decimal("1234.5"),
        "order_types": rules(TEST).order_types - {"LIMIT"} | {"ICEBERG"}})
    store.save(TEST, new, rig.now)
    n = one(rig.tick())
    assert n.kind == "RULES" and not n.urgent and n.title == "⚠️ SÀN ĐỔI QUY ĐỊNH · BTC"
    assert content(n.body).startswith("Binance (Testnet) vừa đổi: ")
    changed = content(n.body).split("đổi: ")[1].split(".")[0].split(", ")
    assert sorted(changed) == ["bước giá", "giá trị lệnh nhỏ nhất", "loại lệnh"]
    rig.boot()
    assert rig.mins(1) == []  # không báo lại sau khi khởi động lại
    store.save(MAIN, rules(MAIN), rig.now)
    store.save(MAIN, replace_delivery(rules(MAIN), T0 + 30 * 24 * H), rig.now)
    assert "Binance (sàn thật) vừa đổi: ngày gỡ cặp." in one(rig.tick()).body


def replace_delivery(r, at):
    return r.model_copy(update={"delivery_at": at})


def test_delisting_is_urgent_per_pair(mem):
    v = mem.views[MAIN, BTC]
    mem.views[MAIN, BTC] = replace(v, rules=replace_delivery(v.rules, T0 + 48 * H))
    mem.blocks = [EntryBlock(R.DELIST, BTC)]
    n = one(mem.tick())
    assert n.kind == "PAIR_GONE:BTCUSDT" and n.urgent
    assert "Trên sàn thật: sẽ bị gỡ lúc 12:00 25/12." in n.body
    e = mem.views[TEST, ETH]
    mem.views[TEST, ETH] = replace(e, status=INVALID, error="SYMBOL_NOT_LISTED")
    mem.blocks = [EntryBlock(R.DELIST, BTC), EntryBlock(R.PAIR_UNUSABLE, ETH)]
    n = one(mem.mins(10))  # không kèm thêm tin "mất dữ liệu"
    assert n.kind == "PAIR_GONE:ETHUSDT"
    assert "Trên Testnet: không còn trong danh sách của sàn" in n.body


def test_halted_symbol_and_unreadable_rules(mem):
    v = mem.views[TEST, BTC]
    settling = v.rules.model_copy(update={"status": "SETTLING"})
    mem.views[TEST, BTC] = replace(v, status=INVALID, error="STATUS_SETTLING", rules=settling)
    assert "Trên Testnet: sàn đang không cho giao dịch." in one(mem.tick()).body
    mem.views[TEST, BTC] = replace(v, status=STALE)
    assert mem.mins(30) == []  # không đọc được sàn: chưa được nói là đã bình thường
    mem.views[TEST, BTC] = v
    assert kinds(mem.mins(5)) == ["PAIR_GONE:BTCUSDT/hết"]
    mem.views[TEST, ETH] = replace(mem.views[TEST, ETH], status=INVALID, error="BAD_RULES")
    mem.blocks = [EntryBlock(R.PAIR_UNUSABLE, ETH)]
    assert "Không đọc được quy định của sàn: ETH." in one(mem.mins(3)).body


# --- khóa, đồng hồ, sao lưu, ổ đĩa, job -----------------------------------------------------------

def test_key_problems(mem):
    mem.key.snapshot = KeyCheckSnapshot("UNKNOWN", ("TIMEOUT",))
    assert mem.tick(89) == []
    assert "Chưa hỏi được Binance về quyền của khóa." in one(mem.tick()).body
    mem.key.snapshot = KeyCheckSnapshot("FAILED", ("ENABLEWITHDRAWALS_ON", "IPRESTRICT_OFF"))
    n = one(mem.tick())
    assert n.kind == "KEY_UNSAFE" and n.urgent
    assert "Khóa đang cho phép RÚT TIỀN.\nKhóa chưa giới hạn máy được dùng." in n.body
    assert kinds(mem.mins(10)) == ["KEY_UNKNOWN/hết"]
    mem.key.snapshot = KeyCheckSnapshot("RUNNING")
    mem.boot()
    assert mem.mins(30) == []
    mem.key.snapshot = KeyCheckSnapshot("OK")
    assert kinds(mem.mins(5)) == ["KEY_UNSAFE/hết"]


def test_key_failed_only_because_of_418_is_not_a_second_message(mem):
    mem.guards[0].after_response(418, {})
    mem.key.snapshot = KeyCheckSnapshot("FAILED", ("IP_BANNED",))
    assert kinds(mem.mins(30)) == ["IP_BANNED"]


def test_clock_counts_measurements_not_ticks(mem):
    def measured(**kw):
        mem.clock.snapshot = replace(CLOCK_OK, host_measured_at=mem.now, **kw)
    measured(host_state="WARN", host_offset_s=-3.24, binance_state="SKEW_TOO_HIGH",
             binance_offset_ms=-3240)
    assert mem.mins(10) == []  # vẫn là một lần đo
    measured(host_state="WARN", host_offset_s=-3.24, binance_state="SKEW_TOO_HIGH",
             binance_offset_ms=-3240)
    n = one(mem.tick())
    assert "Đồng hồ máy lệch 3,24 giây so với giờ chuẩn." in n.body
    for _ in range(3):
        measured(host_state="UNKNOWN", host_offset_s=None, binance_state="UNREACHABLE")
        assert mem.tick() == []  # không đo được không phải là đã đúng
    measured()
    assert mem.mins(3) == []
    measured()
    assert kinds(mem.tick()) == ["CLOCK_SKEW/hết"]


def test_backup(mem):
    mem.backup = BackupInfo("FAILED", T0 - 9 * H, None, 3, 24)
    n = one(mem.tick())
    assert "Lần sao lưu lúc 03:00 bị lỗi." in n.body and not n.urgent
    mem.backup = BackupInfo("MISSING")
    assert mem.tick(179) == []
    assert kinds(mem.tick()) == ["BACKUP_MISSING"]
    mem.backup = BackupInfo("STALE", T0 - 30 * H, None, 3, 24)
    assert kinds(mem.mins(5)) == ["BACKUP_MISSING/hết"]  # BACKUP_BAD vẫn đang mở
    mem.backup = BackupInfo("OK", mem.now, "a", 3, 24)
    assert "Bản mới nhất lúc" in one(mem.mins(5)).body
    mem.backup = BackupInfo("DISABLED")
    assert mem.mins(60) == []


def test_disk_levels_and_slack(mem):
    def disk(pct, name="docker"):
        mem.disks = [DiskUsage(name, "WARN" if pct > 85 else "OK", pct, 5.0)]
    disk(85.0)
    assert mem.mins(5) == []
    disk(86.0)
    assert mem.tick() == [] and kinds(mem.tick()) == ["DISK_WARN:docker"]
    disk(84.5)
    assert mem.mins(60) == []  # sát ngưỡng: chưa tính là hết
    disk(95.0)
    n = one(mem.mins(5))
    assert n.kind == "DISK_FULL:docker" and n.urgent
    disk(90.0)
    assert kinds(mem.mins(60)) == ["DISK_FULL:docker/hết"]
    disk(84.0)
    assert kinds(mem.mins(5)) == ["DISK_WARN:docker/hết"]
    mem.disks = [DiskUsage("docker", "UNKNOWN", None, None)]
    assert mem.mins(60) == []
    disk(97.0)
    assert kinds(mem.mins(60)) == ["DISK_FULL:docker"]  # một ổ đầy, một tin


def add_job(rig, job, state, subject="BTCUSDT|1h", kind="TECHNICAL", error=None):
    with rig.repo.engine.begin() as conn:
        conn.execute(insert(event_log).values(
            event_id=job, event_type="X", subject=subject, version="1", occurred_at=rig.now,
            known_at=rig.now, recorded_at=rig.now, payload={}))
    s = JobLogStore(rig.repo)
    s.write(JobRow(job, job, kind, "1", JobState.RUNNING, 3, rig.now))
    done = state is JobState.SUCCEEDED
    s.write(JobRow(job, job, kind, "1", state, 3, rig.now, None if done else error,
                   {} if done else None))


def test_dead_job_until_the_same_part_works_again(rig):
    add_job(rig, "a", JobState.DEAD, error="ValueError")
    n = one(rig.tick())
    assert n.kind == "JOB_BAD:TECHNICAL"
    assert "Phân tích kỹ thuật (BTC): bị lỗi, thử lại vẫn không được." in n.body
    add_job(rig, "b", JobState.SUCCEEDED, subject="ETHUSDT|1h")
    assert rig.mins(10) == []  # ETH chạy được không có nghĩa BTC đã chạy lại
    add_job(rig, "c", JobState.DEAD, error="ValueError")
    assert rig.mins(10) == []  # hỏng lần nữa: cùng một sự cố
    add_job(rig, "c2", JobState.FAILED, error="ValueError")
    assert rig.mins(10) == []  # đang thử lại: chưa phải là đã chạy được
    add_job(rig, "d", JobState.SUCCEEDED)
    assert kinds(rig.mins(5)) == ["JOB_BAD:TECHNICAL/hết"]
    add_job(rig, "e", JobState.FAILED, error="ValueError")
    assert rig.mins(5) == []  # còn được thử lại


def test_dead_job_aging_out_is_not_recovery(rig):
    add_job(rig, "a", JobState.DEAD, kind="NEWS", subject="FED_NEWS:x", error="KeyError")
    assert kinds(rig.tick()) == ["JOB_BAD:NEWS"]
    rig.now += 25 * H
    assert kinds(rig.mins(30)) == ["SLEPT"]


def test_stuck_job_and_stopped_loop(mem):
    mem.stuck = {"TECHNICAL"}
    assert "Phân tích kỹ thuật: đang bị treo." in one(mem.tick()).body
    mem.scanning = False
    got = mem.tick(5 + 29)
    assert got == [] and kinds(mem.tick(2)) == ["LOOP_STOPPED"]


def test_loop_error_is_an_incident_without_its_code(mem):
    mem.jobs.error = "KeyError"
    n = one(mem.tick(30))
    assert n.kind == "LOOP_STOPPED" and "KeyError" not in n.body


# --- DB hỏng, nguồn hỏng (8-C14) ------------------------------------------------------------------

def test_db_down_is_reported_from_memory(rig, monkeypatch):
    def boom(*a, **k):
        raise OperationalError("SELECT bí mật", {}, Exception("x"))
    rig.scanner.error = "OperationalError"
    with monkeypatch.context() as m:
        m.setattr(rig.w._facts, "safety_after", boom)
        m.setattr(rig.store, "add", lambda new: 0)
        assert rig.tick(5) == []
        n = one(rig.tick())
        assert n.kind == "DB_ERROR" and n.urgent and "bí mật" not in n.body
        assert rig.mins(20) == []  # bộ điều phối đứng vì cùng nguyên nhân: không nhắn thêm
        rig.guards[0].after_response(418, {})
        assert kinds(rig.tick()) == ["IP_BANNED"]  # DB hỏng vẫn báo được chuyện khác
    rig.scanner.error = None
    rig.safety.halt("IP_BANNED", trigger_source="binance-gateway", actor="system")
    assert kinds(rig.tick()) == ["SAFETY"]
    assert kinds(rig.mins(5)) == ["DB_ERROR/hết"]


def test_db_down_at_the_very_first_tick(db, monkeypatch):
    rig = Rig(db)
    with monkeypatch.context() as m:
        m.setattr(rig.store, "last_at", lambda k: (_ for _ in ()).throw(
            OperationalError("x", {}, Exception("x"))))
        m.setattr(rig.store, "add", lambda new: 0)
        assert kinds(rig.tick(6)) == ["DB_ERROR"]
    assert kinds(rig.tick()) == ["HELLO"]  # DB có lại thì mới đọc mốc


def test_write_only_failure_warns_about_the_halt_button(mem):
    mem.recorder.unsaved = 3
    n = one(mem.tick(6))
    assert "không lưu được" in n.body and "Nút Dừng khẩn" in n.body


@pytest.mark.parametrize("name", ["key", "clock", "jobs", "backup", "disk", "gate"])
def test_one_broken_source_does_not_silence_the_rest(rig, name, caplog):
    if name == "gate":
        rig.blocks = ZeroDivisionError()
    elif name == "backup":
        rig.backup = SimpleNamespace()
    elif name == "disk":
        rig.disks = [None]
    elif name == "jobs":
        rig.jobs.stuck = lambda: 1 / 0
    else:
        setattr(rig, name, type("Bad", (), {"snapshot": property(lambda _: 1 / 0)})())
        rig.boot()
    rig.guards[0].after_response(418, {})
    rig.safety.halt("KILL_SWITCH", trigger_source="dashboard", actor="user")
    assert sorted(kinds(rig.mins(10))) == ["IP_BANNED", "SAFETY"]
    assert sum(r.getMessage() == "không đọc được nguồn cảnh báo" for r in caplog.records) == 1


def test_storm_of_errors_stays_small(mem):
    """8-C12: mọi thứ hỏng một lúc, chập chờn mỗi nhịp suốt một giờ."""
    got = []
    for i in range(360):
        bad = i % 2 == 0
        mem.blocks = [*STALE_BOTH, EntryBlock(R.MAINTENANCE)] if bad else STALE_BOTH
        mem.backup = BackupInfo("FAILED" if bad else "OK", T0, None, 3, 24)
        mem.disks = [DiskUsage("docker", "WARN", 96.0 if bad else 80.0, 1.0)]
        mem.stuck = {"TECHNICAL"} if bad else set()
        got += mem.tick()
    assert len(got) <= 5, kinds(got)


# --- lời văn --------------------------------------------------------------------------------------

def test_every_rule_has_titles():
    assert set(texts.TITLES) == set(RULES)


def test_every_code_the_user_could_see_has_words():
    """Mã mới thêm sau này phải có chữ, không được lọt nguyên mã vào tin."""
    assert set(texts.STATE) == set(SafetyState)
    assert set(texts.MODE) == {m.value for m in TradingMode}
    assert set(texts.EVENT) == {e.value for e in EconomicEvent}
    assert {r.value for r in watch.DATA_REASONS} == set(texts.DATA_REASON)
    assert set(SymbolRules.model_fields) - {"symbol", "env", "read_at"} >= set(texts.FIELD)
    for code in ("KILL_SWITCH", "IP_BANNED", "BREAK_GLASS_X", "MA_LA_SAU_NAY"):
        assert "_" not in texts.reason(code)


def test_unknown_key_problem_is_still_told_in_words(mem):
    mem.key.snapshot = KeyCheckSnapshot("FAILED", ("LA_ON", "LA2_ON"))
    assert content(one(mem.tick()).body).count("Quyền của khóa chưa đúng.") == 1


@pytest.mark.parametrize("off,want", [
    ({"binance_state": "SKEW_TOO_HIGH", "binance_offset_ms": 1500},
     "lệch 1,5 giây so với Binance."),
    ({"binance_state": "BAD_SERVER_TIME"}, "Giờ của máy và của Binance không khớp nhau.")])
def test_clock_wrong_only_against_binance(mem, off, want):
    for _ in range(2):
        mem.clock.snapshot = replace(CLOCK_OK, host_measured_at=mem.now, **off)
        got = mem.tick()
    assert want in one(got).body


def test_fields_with_the_same_name_are_listed_once():
    old = rules(TEST)
    new = old.model_copy(update={"min_qty": old.min_qty * 2, "market_min_qty": old.min_qty * 3})
    assert texts.rules_change(old, new) == "khối lượng nhỏ nhất"


def test_a_moment_is_not_written_as_a_range():
    m = texts.closed("MAINTENANCE", "TESTNET", T0 + timedelta(minutes=5), "", reported=T0, since=T0,
                     until=T0 + timedelta(seconds=20), times=1, lines=[])
    assert content(m) == "Bị lúc 12:00."


def test_extra_line_goes_above_the_time():
    m = texts.message("🔔", "A", "MAINNET", T0, ["b"], "BTC")
    assert m == "🔔 A · BTC\n\nb\n\n🕒 12:00 · 23/12/2026 · Sàn thật"
    assert texts.extend(m, ["c", "d"]) == m.replace("b\n", "b\nc\nd\n")
    assert texts.extend(m, []) == m
    assert texts.extend("🟡 CŨ · TESTNET\n12:00\n\nx", ["c"]).endswith("x\nc")  # tin kiểu cũ


def test_very_long_content_never_loses_the_time():
    m = texts.message("🔔", "A", "TESTNET", T0, ["x" * 5000])
    assert len(m) < 3000 and m.endswith("…\n\n🕒 12:00 · 23/12/2026 · Testnet")


@pytest.mark.parametrize("body", [
    "🟡 MẤT DỮ LIỆU BINANCE · TESTNET\n12:06 23/12 (giờ VN) · BTC, ETH\nGiá đứng: BTC.",
    "⚠️ MẤT DỮ LIỆU GIÁ · BTC, ETH\n\nGiá đứng yên: BTC.\n\n🕒 12:06 · 23/12/2026 · Testnet"])
def test_incident_opened_before_the_update_closes_with_the_same_pairs(body):
    """Tin mở sự cố đang nằm trong DB có thể là tin kiểu cũ."""
    rig = Rig(None)
    rig.store.all = [Notice("h", "HELLO", T0 - H, "x"), Notice("n", "DATA_LOST", T0 - H, body)]
    end = one(rig.mins(9))
    assert end.closes == "n" and end.title == "✅ CÓ LẠI DỮ LIỆU GIÁ · BTC, ETH"


@pytest.mark.parametrize("v,want", [
    (Decimal("1546.230"), "1.546,23"), (Decimal("0.0001"), "0,0001"), (Decimal("100"), "100"),
    (Decimal("1E+3"), "1.000"), (Decimal("1234567.5"), "1.234.567,5"), (0, "0"), (-3.24, "-3,24"),
    (91.0, "91")])
def test_vietnamese_numbers(v, want):
    assert texts.number(v) == want


@pytest.mark.parametrize("d,want", [
    (30 * SEC, "chưa tới 1 phút"), (MIN, "1 phút"), (59 * MIN, "59 phút"), (H, "1 giờ"),
    (90 * MIN, "1 giờ 30 phút"), (24 * H, "1 ngày"), (51 * H, "2 ngày 3 giờ"),
    (-H, "chưa tới 1 phút")])
def test_spans(d, want):
    assert texts.span(d) == want


def test_clock_shows_the_date_only_when_needed():
    assert texts.clock(T0, T0 + H) == "12:00"
    assert texts.clock(datetime(2026, 12, 22, 16, 59, tzinfo=UTC), T0) == "23:59 22/12"
    assert texts.clock(datetime(2027, 1, 1, 0, 0, tzinfo=UTC), T0) == "07:00 01/01/2027"


# --- cả đường đi: backend thật, Telegram giả (8-C15) ---------------------------------------------

def wait_for(cond, limit=10.0):
    end = time.monotonic() + limit
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


@pytest.fixture
def cfg():
    return load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})


def sender(repo, base_url, timeout=1.0):
    tg = load_telegram({TOKEN_VAR: TOKEN, CHAT_VAR: CHAT})
    return TelegramSender(TelegramClient(tg.token, tg.chat_id, base_url=base_url,
                                         timeout=httpx.Timeout(timeout)),
                          NoticeStore(repo), "TESTNET")


def test_halt_button_reaches_telegram(db, cfg, monkeypatch):
    monkeypatch.setattr(watch, "TICK", 0.05)
    with fake_telegram() as tg:
        app = create_app(db, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=(),
                         telegram=sender(db, tg.url))
        with TestClient(app, base_url=URL) as c:
            assert wait_for(lambda: any("ĐÃ BẬT CẢNH BÁO" in t for t in tg.texts))
            c.post("/api/auth/login", json={"password": PASSWORD}, headers={"Origin": URL})
            r = c.post("/api/safety", json={"action": "HALT"}, headers={"Origin": URL})
            assert r.status_code == 200, r.text
            assert wait_for(lambda: any("BOT ĐÃ DỪNG KHẨN" in t for t in tg.texts))
            assert wait_for(lambda: app.state.telegram.state.waiting == 0)
            raw = c.get("/api/status").text
            v = json.loads(raw)["telegram"]
            assert (v["setup"], v["watching"], v["error"], v["waiting"]) == ("READY", True, None, 0)
            assert v["last_sent_at"] is not None and v["order_strategies"] == []
            assert TOKEN not in raw and CHAT not in raw
        halt = next(g for g in tg.got if "BOT ĐÃ DỪNG KHẨN" in g["text"])
        assert halt["disable_notification"] is False and halt["chat_id"] == int(CHAT)
        # Khởi động lại: không gửi lại tin cũ.
        app = create_app(db, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=(),
                         telegram=sender(db, tg.url))
        with TestClient(app, base_url=URL):
            assert wait_for(lambda: app.state.alerts.checked_at is not None)
            assert wait_for(lambda: app.state.telegram.state.waiting == 0)
            time.sleep(0.3)
        for title in ("ĐÃ BẬT CẢNH BÁO", "BOT ĐÃ DỪNG KHẨN"):
            assert sum(title in t for t in tg.texts) == 1


def test_dead_telegram_does_not_slow_the_dashboard(db, cfg, monkeypatch):
    monkeypatch.setattr(watch, "TICK", 0.05)
    with fake_telegram() as tg:
        tg.script = ["hang"] * 50
        app = create_app(db, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=(),
                         telegram=sender(db, tg.url, timeout=30))
        with TestClient(app, base_url=URL) as c:
            assert wait_for(lambda: tg.got)  # đang treo giữa chừng một lần gửi
            t = time.monotonic()
            c.post("/api/auth/login", json={"password": PASSWORD}, headers={"Origin": URL})
            r = c.post("/api/safety", json={"action": "HALT"}, headers={"Origin": URL})
            assert r.status_code == 200 and time.monotonic() - t < 2
            assert not app.state.safety.allows_new_orders()
            t = time.monotonic()
        assert time.monotonic() - t < 8  # tắt được dù Telegram vẫn treo
        tg.release.set()
        # Bên kia nhả ra thì luồng gửi phải hết ngay, không sống tiếp tới hết 30 giây chờ.
        app.state.telegram._thread.join(5)
        assert not app.state.telegram._thread.is_alive()


def view(c):
    c.post("/api/auth/login", json={"password": PASSWORD}, headers={"Origin": URL})
    return c.get("/api/status").json()["telegram"]


def test_no_telegram_no_thread_no_rows(db, cfg):
    app = create_app(db, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=(),
                     telegram_setup=TelegramSetup.BAD_TOKEN)
    with TestClient(app, base_url=URL) as c:
        assert view(c) == {"setup": "BAD_TOKEN", "watching": False, "last_sent_at": None,
                           "error": None, "last_error": None, "error_at": None, "waiting": None,
                           "order_strategies": []}
    assert app.state.alerts is None
    with db.engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(notices)) == 0


def test_dashboard_sees_a_stopped_watcher(db, cfg):
    at = [T0]
    out = SimpleNamespace(put=lambda new: None, state=SenderState(), start=lambda: None,
                          stop=lambda t: None)
    app = create_app(db, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=(), telegram=out,
                     clock=lambda: at[0])
    app.state.alerts.start = lambda: None  # luồng không chạy; test tự gọi từng nhịp
    with TestClient(app, base_url=URL) as c:
        assert view(c)["watching"] is False
        app.state.alerts.run_once()
        at[0] += 2 * MIN
        assert view(c)["watching"] is True
        at[0] += SEC
        assert view(c)["watching"] is False


def test_facts_survive_a_dead_database():
    dead = SqlRepository(create_engine(
        "postgresql+psycopg://x:x@127.0.0.1:1/x", connect_args={"connect_timeout": 1}))
    with pytest.raises(OperationalError):
        AlertFacts(dead).safety_after(0)


def test_alert_lost_in_memory_is_reported_after_restart(rig, monkeypatch):
    """DB không nhận tin HALT, backend chết ngay sau đó: bật lại phải báo lần HALT ấy, dù tin mở lại
    đi sau nó đã được ghi."""
    kw = {"trigger_source": "dashboard", "actor": "user"}
    rig.safety.halt("KILL_SWITCH", **kw)
    with monkeypatch.context() as m:
        m.setattr(rig.store, "add", lambda new: 0)
        assert kinds(rig.tick()) == ["SAFETY"]
    rig.safety.resume("USER_RESUME", reauthenticated=True, **kw)
    assert kinds(rig.tick()) == ["SAFETY"]
    rig.boot()
    assert "🚨 BOT ĐÃ DỪNG KHẨN" in [n.title for n in rig.tick()]
    rig.boot()
    assert rig.mins(1) == []
