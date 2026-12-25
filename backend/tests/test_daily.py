"""NTF-04: tin tóm tắt mỗi sáng và nhắc trước tin mạnh."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from crypto_trading.account.books import LedgerView
from crypto_trading.account.feed import AccountStatus
from crypto_trading.account.review import DayResult
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, EconomicEvent, OfficialSource, TradingMode
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ingestion.sources.base import CalendarEntry
from crypto_trading.notify import texts
from crypto_trading.notify.daily import Daily, DailySources, clusters, episodes
from crypto_trading.notify.my_day import MyDay
from crypto_trading.notify.notice import VN, Notice
from crypto_trading.ops.backup_status import BackupInfo
from crypto_trading.ops.disk import DiskUsage
from crypto_trading.ops.key_monitor import KeyCheckSnapshot
from crypto_trading.orchestrator.jobs import JobState
from crypto_trading.safety.entry_gate import BlockReason, EntryBlock
from crypto_trading.storage.alerts import AlertFacts
from crypto_trading.storage.block_log import BLOCKED, CLEARED, START, BlockLogStore, LogRow
from crypto_trading.storage.notices import NoticeStore
from crypto_trading.storage.official import CalendarRow, CalendarStore
from tests.test_alerts import BTC, ETH, NO_FACTS, STALE_BOTH, STEP, Rig, db, kinds, one  # noqa: F401
from tests.test_auth import HASH, URL
from tests.test_market_facts import TEST
from tests.wording import content

E, R = EconomicEvent, BlockReason
SEC, MIN, H = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)


def vn(hm: str, day: int = 23) -> datetime:
    h, m = hm.split(":")
    return datetime(2026, 12, day, int(h), int(m), tzinfo=VN).astimezone(UTC)


def cal(event, at, *, all_day=False, removed=False, **detail):
    return CalendarRow(OfficialSource.BEA_CALENDAR, f"{event.value}:{at.isoformat()}", 0, event, at,
                       all_day, removed, detail, at - 99 * H)


PCE = cal(E.PCE, vn("20:30"), period="2026-11", estimate=None)
GDP = cal(E.GDP, vn("20:30"), period="2026Q3", estimate="THIRD")


class DRig(Rig):
    """``Rig`` thêm phần tin hằng ngày; bắt đầu lúc ``start`` giờ VN."""

    def __init__(self, start="06:50", day=23):
        self.calendar, self.log, self.job_rows, self.boom = [], [], [], set()
        self.holding = self.mine = self.bot = None
        super().__init__(None)
        self.now = vn(start, day)
        self.backup = BackupInfo("OK", vn("03:10", day), "a.dump", 3, 24)
        self.boot()

    def _get(self, name, value):
        if name in self.boom:
            raise OperationalError("SELECT bí mật", {}, Exception())
        return value

    def boot(self):
        super().boot()
        facts = SimpleNamespace(**{**vars(NO_FACTS), "blocks_since": lambda t: self._get(
            "log", [r for r in self.log if r.at >= t])})
        store = SimpleNamespace(opened_since=self.store.opened_since, known=lambda ids: self._get(
            "known", self.store.known(ids)))
        self.w._daily = Daily(DailySources(
            SimpleNamespace(blocks=self._blocks), SimpleNamespace(read=self._read), facts, store,
            SimpleNamespace(recent=lambda **k: self._get("jobs", self.job_rows)),
            lambda: self._get("mode", TradingMode.PAPER), lambda: self._get("backup", self.backup),
            lambda: self._get("disk", self.disks), self.key,
            lambda: self._get("holding", self.holding), self.mine, self.bot), "TESTNET")

    def _read(self, *, as_of, start, end):
        return self._get("calendar", sorted((r for r in self.calendar if start <= r.event_at < end),
                                            key=lambda r: (r.event_at, r.key)))

    def until(self, hm, day=23):
        out = []
        while self.now < vn(hm, day):
            out += self.tick()
        return [n for n in out if n.kind != "HELLO"]


@pytest.fixture
def day():
    return DRig()


# --- tóm tắt -------------------------------------------------------------------------------------


def test_summary_of_a_good_day(day):
    day.calendar = [PCE, GDP]
    day.job_rows = [SimpleNamespace(state=s, attempt=a) for s, a in (
        (JobState.SUCCEEDED, 1), (JobState.SUCCEEDED, 3), (JobState.RUNNING, 1))]
    assert day.until("06:59") == []
    n = one(day.until("07:05"))
    assert n.body == (
        "📋 TÓM TẮT 24 GIỜ\n\n"
        "🤖 Bot: đang tạm dừng, chưa mở lần nào.\n"
        "💼 Chế độ: giả lập. Bot chưa có phần đặt lệnh nên không tự vào lệnh nào.\n"
        "🎯 Chiến lược đã đạt bài kiểm: chưa có.\n"
        "🔔 Cảnh báo: không có.\n"
        "📈 Dữ liệu giá: đang đủ, không đứt lần nào.\n"
        "🧠 Phân tích: xong 2 lần, không lỗi.\n"
        "💾 Sao lưu: xong lúc 03:10.\n"
        "💽 Ổ chứa dữ liệu app: đã dùng 41 %.\n"
        "🔑 Khóa Binance: chưa cần dùng.\n\n"
        "📅 Tin Mỹ 48 giờ tới:\n"
        "• 20:30 hôm nay: GDP quý 3/2026 (ước tính lần 3); PCE tháng 11/2026.\n\n"
        "🕒 07:00 · 23/12/2026 · Testnet")
    assert n.kind == "SUMMARY" and not n.urgent and n.expires_at == vn("10:00")


def test_summary_has_the_demo_bot(day):
    day.bot = lambda now: ["🧪 Bot tiền giả: 24 giờ qua không đóng lệnh nào."]
    day.boot()
    text = one(day.until("07:05")).body
    assert "🧪 Bot tiền giả: 24 giờ qua không đóng lệnh nào." in text
    assert "Bot chỉ tự đánh bằng tiền giả trên sàn thử." in text


def test_one_summary_a_day_even_after_restart(day):
    assert kinds(day.until("07:01")) == ["SUMMARY"]
    day.boot()
    assert day.until("11:00") == []
    day.now = vn("06:50", 24)
    day.boot()
    # Bot tắt 20 giờ thì có tin riêng; ở đây chỉ xem tin tóm tắt.
    assert "SUMMARY" in kinds(day.until("07:05", 24))


@pytest.mark.parametrize("start,sent", [("09:50", True), ("09:58", False), ("10:00", False),
                                        ("06:00", False)])
def test_summary_is_late_but_never_stale(start, sent):
    r = DRig(start)
    # Vừa khởi động: đợi nạp giá xong (3 phút) mới nói về tình trạng dữ liệu.
    assert ("SUMMARY" in kinds(r.mins(20))) is sent


def test_summary_waits_for_prices_after_waking(day):
    day.until("06:55")
    day.blocks = STALE_BOTH
    day.now = vn("08:00")
    assert "SUMMARY" not in kinds(day.tick(18))
    day.blocks = []
    assert "Dữ liệu giá: đang đủ," in [n for n in day.tick(3) if n.kind == "SUMMARY"][0].body


def test_summary_says_what_is_wrong(day):
    day.blocks = [*STALE_BOTH, EntryBlock(R.CALENDAR_UNKNOWN, event=E.CPI)]
    day.disks = [DiskUsage("docker", "WARN", 97.25, 1.0),
                 DiskUsage("backup", "UNKNOWN", None, None)]
    day.backup = BackupInfo("STALE", vn("03:10", 20), None, None, 24)
    day.key.snapshot = KeyCheckSnapshot("UNKNOWN", ("TIMEOUT",))
    day.job_rows = [SimpleNamespace(state=JobState.DEAD, attempt=3)]
    t = vn("22:00", 22)
    day.log = [LogRow("1", t, BLOCKED, "PRICE_STALE", BTC), LogRow("2", t + H, CLEARED,
                                                                  "PRICE_STALE", BTC),
               LogRow("3", t + H, BLOCKED, "FUNDING_HIGH", ETH),
               LogRow("4", vn("05:00", 22), BLOCKED, "PRICE_STALE", BTC)]  # quá 24 giờ
    text = [n for n in day.until("07:05") if n.kind == "SUMMARY"][0].body
    for want in ("🔔 Cảnh báo: 3 tin, 1 tin nặng.",
                 "❗ Chưa hết: MẤT DỮ LIỆU GIÁ, báo lúc 06:55.",
                 "❗ Chưa hết: Ổ ĐĨA SẮP HẾT CHỖ, báo lúc 06:50.", "❗ Chưa hết: SAO LƯU BỊ LỖI",
                 "Dữ liệu giá: đang THIẾU, bị đứt 1 lần.",
                 "Tạm không mở lệnh theo luật: funding cao 1 lần.",
                 "Phân tích: xong 0 lần, LỖI 1 lần.",
                 "Sao lưu: QUÁ HẠN, bản cuối lúc 03:10 20/12.",
                 "Ổ chứa dữ liệu app: đã dùng 97,25 %.", "Ổ chứa bản sao lưu: không đọc được.",
                 "Khóa Binance: chưa kiểm được.", "KHÔNG BIẾT giờ ra tin: CPI."):
        assert want in text, want
    assert "không có tin lớn" not in text


def test_a_broken_source_costs_one_line_not_the_message(day):
    day.boom = {"log", "jobs", "mode", "backup", "disk", "calendar"}
    text = [n for n in day.until("07:05") if n.kind == "SUMMARY"][0].body
    for name in ("🤖 Bot", "📈 Dữ liệu giá", "🧠 Phân tích", "💾 Sao lưu", "💽 Ổ đĩa", "📅 Tin Mỹ"):
        assert f"\n{name}: không đọc được." in text
    assert "Khóa Binance: chưa cần dùng" in text and "bí mật" not in text
    day.boom = set()
    assert "SUMMARY" not in kinds(day.until("07:30"))


def test_summary_calendar_lines(day):
    day.calendar = [
        cal(E.FOMC_STATEMENT, vn("12:00", 22), all_day=True),  # ngày Mỹ còn tới 12:00 hôm nay
        cal(E.CPI, vn("12:00", 21), all_day=True), cal(E.NFP, vn("06:00")),
        cal(E.GDP, vn("20:30"), removed=True)]
    text = one(day.until("07:05")).body
    assert content(text).endswith("Tin Mỹ 48 giờ tới:\n• Ngày 22/12 bên Mỹ, chưa rõ giờ: "
                                  "quyết định lãi suất Fed.")
    day.calendar = []
    day.now = vn("06:50", 24)
    day.boot()
    text = [n for n in day.until("07:05", 24) if n.kind == "SUMMARY"][0].body
    assert content(text).endswith("Tin Mỹ 48 giờ tới: không có tin lớn.")


def test_queue_that_cannot_be_written_does_not_flood(day):
    # Ổ đĩa đầy: đọc được, ghi không được. Phần gửi giữ tin trong bộ nhớ; ở đây không xếp lại.
    day.put = lambda new: None
    day.calendar = [cal(E.CPI, vn("07:30"))]
    assert sorted(kinds(day.until("07:29"))) == ["REMIND", "SUMMARY"]


def test_gate_that_cannot_answer_is_not_good_data(day):
    day.blocks = [EntryBlock(R.GATE_ERROR)]
    text = [n for n in day.until("07:05") if n.kind == "SUMMARY"][0].body
    assert "Dữ liệu giá: không xét được," in text


def test_database_down_at_seven_only_delays(day):
    day.until("06:58")
    day.boom = {"known"}
    assert "SUMMARY" not in kinds(day.until("07:20"))
    day.boom = set()
    assert "SUMMARY" in kinds(day.tick())


# --- nhắc tin ------------------------------------------------------------------------------------


@pytest.fixture
def eve():
    return DRig("19:30")


def test_reminder_half_an_hour_before(eve):
    eve.calendar = [PCE, GDP]
    assert eve.until("19:59") == []
    n = one(eve.until("20:29"))
    assert n.body == (
        "📅 SẮP CÓ TIN KINH TẾ MỸ\n\n"
        "20:30 hôm nay: GDP quý 3/2026 (ước tính lần 3); PCE tháng 11/2026.\n"
        "⛔ Bot không mở lệnh mới từ 20:15 tới 20:45.\n\n"
        "🕒 20:00 · 23/12/2026 · Testnet")
    assert n.kind == "REMIND" and not n.urgent and n.expires_at == vn("20:30")
    eve.boot()
    assert eve.until("21:30") == []


def test_reminder_names_what_the_user_holds(eve):
    eve.calendar, eve.holding = [PCE], "📌 Bạn đang giữ: ETH (LONG)."
    body = one(eve.until("20:29")).body
    assert "tới 20:45.\n📌 Bạn đang giữ: ETH (LONG).\n\n🕒 20:00" in body


def test_reminder_goes_out_even_when_the_account_part_breaks(eve):
    eve.calendar = [PCE]
    eve.boom.add("holding")
    assert "đang giữ" not in one(eve.until("20:29")).body


def test_only_strong_news_with_a_known_time(eve):
    eve.calendar = [GDP, cal(E.FOMC_MINUTES, vn("20:40")), cal(E.CPI, vn("20:30"), removed=True),
                    cal(E.FOMC_STATEMENT, vn("12:00"), all_day=True),
                    cal(E.NFP, vn("20:30"), all_day=True)]
    assert eve.until("21:30") == []


def test_statement_and_press_conference_share_one_reminder(eve):
    eve.calendar = [cal(E.FOMC_STATEMENT, vn("20:30")), cal(E.FOMC_PRESS_CONFERENCE, vn("21:00"))]
    n = one(eve.until("22:00"))
    assert "20:30 hôm nay: quyết định lãi suất Fed.\n21:00 hôm nay: họp báo Fed.\n" in n.body
    assert "từ 20:15 tới 22:00." in n.body  # họp báo chặn 60 phút (DEC-93)


def test_news_further_apart_gets_its_own_reminder(eve):
    eve.calendar = [cal(E.CPI, vn("20:30")), cal(E.FOMC_STATEMENT, vn("21:01"))]
    assert kinds(eve.until("20:29")) == ["REMIND"] and kinds(eve.until("21:00")) == ["REMIND"]
    assert eve.until("22:30") == []


def test_moved_news_is_announced_again(eve):
    eve.calendar = [PCE]
    assert kinds(eve.until("20:10")) == ["REMIND"]
    eve.calendar = [cal(E.PCE, vn("22:00"))]
    assert eve.until("21:29") == [] and "22:00" in one(eve.until("21:59")).body


@pytest.mark.parametrize("start,sent", [("20:20", True), ("20:29", True), ("20:30", False)])
def test_backend_started_close_to_the_release(start, sent):
    r = DRig(start)
    r.calendar = [PCE]
    assert ("REMIND" in kinds(r.mins(30))) is sent


def test_database_errors_do_not_lose_reminders(eve):
    eve.calendar = [PCE]
    eve.until("19:55")
    eve.boom = {"known"}
    assert "REMIND" not in kinds(eve.until("20:10"))
    eve.boom = {"calendar"}
    assert "REMIND" not in kinds(eve.until("20:12"))
    eve.boom = set()
    assert "REMIND" in kinds(eve.tick())


def test_reminder_survives_a_failing_summary():
    r = DRig("06:50")
    r.calendar = [cal(E.CPI, vn("07:30"))]
    r.until("06:59")
    r.w._daily.summary = lambda *a: 1 / 0
    assert kinds(r.until("07:05")) == ["REMIND"]


def test_clusters_do_not_chain():
    at = vn("20:30")
    rows = [cal(E.CPI, at + k * 20 * MIN) for k in range(5)]
    assert [[(r.event_at - at) // MIN for r in c] for c in clusters(rows)] == [[0, 20], [40, 60],
                                                                              [80]]


# --- đếm số lần chặn -----------------------------------------------------------------------------


def rows_of(*spec):
    """(phút, 'S') hoặc (phút, '+' / '-', lý do, cặp)."""
    t = vn("00:00")
    return [LogRow(str(i), t + m * MIN, {"S": START, "+": BLOCKED, "-": CLEARED}[k], *rest)
            for i, (m, k, *rest) in enumerate(spec)]


@pytest.mark.parametrize("spec,all_,no_loading", [
    ([], 0, 0),
    ([(0, "+", "A", BTC), (0, "+", "A", ETH), (1, "-", "A", BTC), (2, "-", "A", ETH)], 1, 1),
    ([(0, "+", "A", BTC), (1, "-", "A", BTC), (2, "+", "A", BTC)], 2, 2),
    ([(0, "-", "A", BTC)], 0, 0),  # bắt đầu từ trước đoạn đọc
    ([(0, "S"), (0, "+", "A", BTC), (1, "-", "A", BTC)], 1, 0),  # đang nạp giá
    ([(0, "S"), (0, "+", "A", BTC), (4, "-", "A", BTC)], 1, 1),  # nạp mãi không được
    ([(0, "S"), (0, "+", "A", BTC)], 1, 1),  # vẫn chưa hết
    ([(0, "S"), (4, "+", "A", BTC), (5, "-", "A", BTC)], 1, 1),
    # đang bị thì khởi động lại: vẫn là lần cũ
    ([(0, "+", "A", BTC), (9, "S"), (9, "+", "A", BTC), (20, "-", "A", BTC)], 1, 1),
    # khởi động lại, một lúc lâu sau mới bị: lần mới
    ([(0, "+", "A", BTC), (9, "S"), (20, "+", "A", BTC)], 2, 2),
    ([(0, "S"), (0, "+", "A", BTC), (1, "S"), (1, "+", "A", BTC), (2, "-", "A", BTC)], 1, 0),
    # nạp dở thì khởi động lại, rồi không nạp được: vẫn phải đếm
    ([(0, "S"), (0, "+", "A", BTC), (1, "S"), (1, "+", "A", BTC), (30, "-", "A", BTC)], 1, 1),
    ([(0, "+", "B", BTC)], 0, 0)])
def test_episodes(spec, all_, no_loading):
    def group(r):
        return "x" if r.reason == "A" else None
    now = vn("12:00")
    assert episodes(rows_of(*spec), group, now)["x"] == all_
    assert episodes(rows_of(*spec), group, now, skip_loading=True)["x"] == no_loading


# --- lời văn --------------------------------------------------------------------------------------


def test_releases_wording():
    now = vn("07:00")
    assert texts.releases([
        cal(E.FOMC_STATEMENT, vn("02:00", 24)), cal(E.NFP, vn("20:30", 25), period="lạ"),
        cal(E.CPI, vn("12:00", 25), all_day=True, period="2026-12"),
        cal(E.GDP, vn("20:30", 25), period="2026Q4", estimate="LẠ")], now) == [
        "02:00 ngày mai: quyết định lãi suất Fed.",
        "Ngày 25/12 bên Mỹ, chưa rõ giờ: CPI tháng 12/2026.",
        "20:30 25/12: GDP quý 4/2026 (LẠ); việc làm Mỹ (NFP) lạ."]


def test_every_rule_block_has_a_name():
    system = {"CALENDAR_UNKNOWN", "FED_NEWS_UNKNOWN", "MAINTENANCE", "MAINTENANCE_UNKNOWN",
              "DELIST", "PAIR_UNUSABLE", "PRICE_STALE", "CANDLES_BAD", "VOLATILITY_UNKNOWN",
              "GATE_ERROR"}
    assert {r.value for r in R} <= system | set(texts.BLOCK_RULE)


# --- DB thật -------------------------------------------------------------------------------------


def test_through_the_real_backend(db):  # noqa: F811
    now = vn("06:59")
    CalendarStore(db).sync(OfficialSource.BEA_CALENDAR, [
        CalendarEntry("PCE:2026-11", E.PCE, vn("07:20"), False, {"period": "2026-11"}),
        CalendarEntry("CPI:x", E.CPI, vn("12:00"), True, {})], now - H)
    BlockLogStore(db).write([
        LogRow("a", now - 25 * H, BLOCKED, "PRICE_STALE", BTC),
        LogRow("b", now - 2 * H, BLOCKED, "SPREAD_WIDE", BTC, None, now - H),
        LogRow("c", now - H, CLEARED, "SPREAD_WIDE", BTC, None, now - H)])
    old = [Notice(f"n{i}", k, now - age, "x\ny", urgent, closes=closes) for i, (
        k, age, urgent, closes) in enumerate([
            ("SAFETY", H, True, None), ("DATA_LOST", H, False, None), ("DATA_LOST", H, False, "n1"),
            ("SUMMARY", H, False, None), ("DISK_FULL:docker", 25 * H, True, None)])]
    NoticeStore(db).add(old)
    at = [now]
    got: list[Notice] = []
    out = SimpleNamespace(put=got.extend)
    app = create_app(db, load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL}),
                     binance_env=TEST, clock=lambda: at[0], telegram=out)
    w = app.state.alerts
    for _ in range(30):
        at[0] += STEP
        w.run_once()
    by = {n.kind: n for n in got}
    assert "07:20 hôm nay: PCE tháng 11/2026." in by["REMIND"].body
    text = by["SUMMARY"].body
    for want in ("Cảnh báo: 2 tin, 1 tin nặng.", "đang THIẾU, không đứt lần nào.",
                 "Tạm không mở lệnh theo luật: chênh lệch mua/bán giãn 1 lần.",
                 "Phân tích: không chạy lần nào.", "Sao lưu: chưa bật.",
                 "Chế độ: giả lập.", "Bot: đang tạm dừng, chưa mở lần nào.",
                 "07:20 hôm nay: PCE tháng 11/2026.",
                 "Ngày 23/12 bên Mỹ, chưa rõ giờ: CPI.", "KHÔNG BIẾT giờ ra tin:"):
        assert want in text, (want, text)
    assert "không đọc được" not in text
    assert AlertFacts(db).blocks_since(now - 3 * H)[0].log_id == "b"


# --- lệnh người dùng tự đánh (MAN-06, CL-C73) -----------------------------------------------------


class FakeReviews:
    def __init__(self):
        self.ready_at, self.boom = vn("06:00"), False
        self.day = DayResult(D("-5.2051"), D("-0.401"), D("0.05"), 3, True)
        self.week = None

    def ready(self, now):
        if self.boom:
            raise OperationalError("SELECT bí mật", {}, Exception())
        return now >= self.ready_at

    def before(self, now):
        return self.day, self.week


def mine(reviews, *, env=BinanceEnv.MAINNET, complete=True, book=True, holding=None):
    left = SimpleNamespace(day=SimpleNamespace(left=D("31.639")),
                           week=SimpleNamespace(left=D("80")), complete=complete)
    view = SimpleNamespace(book=left) if book else LedgerView(status=AccountStatus.UNREADABLE)
    return MyDay(reviews, lambda: view, lambda: holding, env)


def use(day, m):
    day.mine = m
    day.boot()


def told(day) -> str:
    n = one([x for x in day.until("07:20") if x.kind == "SUMMARY"])
    return n.body[n.body.index("💰"):].rpartition("\n\n")[0]


def test_summary_tells_my_trades(day):
    use(day, mine(FakeReviews(), holding="📌 Bạn đang giữ: BTC (LONG)."))
    assert told(day) == (
        "💰 Lệnh bạn tự đánh, tài khoản thật:\n"
        "• 24 giờ qua: đóng 3 lệnh, lỗ 5,21 USDT (đã tính phí 0,41 USDT, funding nhận 0,05 USDT)."
        "\n• Còn được lỗ: hôm nay 31,63 USDT, tuần này 80 USDT.\n"
        "📌 Bạn đang giữ: BTC (LONG).")


@pytest.mark.parametrize("result, said", [
    (DayResult(D(0), D(0), D(0), 0, False), "không có lệnh nào."),
    (DayResult(D("-0.4"), D("-0.4"), D(0), 0, True),
     "chưa đóng lệnh nào, lỗ 0,4 USDT (đã tính phí 0,4 USDT)."),
    (DayResult(D("7.999"), D(0), D("-0.001"), 1, True),
     "đóng 1 lệnh, lãi 7,99 USDT (đã tính funding trả 0,01 USDT)."),
    (DayResult(D(0), D(0), D(0), 2, True), "đóng 2 lệnh, chưa lãi, chưa lỗ."),
    (DayResult(D(5), D(0), D(0), 1, True, True),
     "đóng 1 lệnh, lãi 5 USDT. Còn thiếu khoản tính bằng đồng khác, chưa quy ra USDT được.")])
def test_day_wording(day, result, said):
    r = FakeReviews()
    r.day = result
    use(day, mine(r, env=BinanceEnv.TESTNET))
    text = told(day)
    assert "tài khoản thử:" in text and f"• 24 giờ qua: {said}\n" in text


def test_monday_also_tells_last_week(day):
    r = FakeReviews()
    r.week = DayResult(D("-12"), D(0), D(0), 9, True)
    use(day, mine(r))
    assert "• Tuần vừa hết: đóng 9 lệnh, lỗ 12 USDT.\n" in told(day)


def test_summary_waits_for_the_day_to_be_read(day):
    r = FakeReviews()
    r.ready_at = vn("07:03")
    use(day, mine(r))
    assert day.until("07:02") == []
    assert "đóng 3 lệnh" in one(day.until("07:05")).body


def test_summary_does_not_wait_forever(day):
    r = FakeReviews()
    r.ready_at = vn("23:00")
    use(day, mine(r, book=False))
    assert day.until("07:09") == []
    n = one(day.until("07:12"))
    assert "• Chưa đọc đủ lịch sử nên chưa tổng kết được 24 giờ qua." in n.body
    assert "Còn được lỗ" not in n.body and "🤖 Bot" in n.body


def test_broken_history_costs_only_its_own_line(day):
    r = FakeReviews()
    r.boom = True
    use(day, mine(r))
    n = one(day.until("07:02"))
    assert n.body.count("💰") == 1 and "💰 Lệnh của bạn: không đọc được." in n.body
    assert "🤖 Bot: đang" in n.body and "bí mật" not in n.body


def test_incomplete_ledger_is_said(day):
    use(day, mine(FakeReviews(), complete=False))
    assert "tuần này 80 USDT. Số này có thể còn thiếu." in told(day)


@pytest.mark.parametrize("at, told_", [
    ("06:59:59", False), ("07:00:00", True), ("09:59:59", True), ("10:00:00", False)])
def test_exact_hours_of_the_summary(day, at, told_):
    *hm, sec = at.split(":")
    now = vn(":".join(hm)) + timedelta(seconds=int(sec))
    assert bool(day.w._daily.summary(now, {})) is told_


@pytest.mark.parametrize("sec, waits", [(599, True), (600, False)])
def test_exactly_how_long_it_waits(day, sec, waits):
    r = FakeReviews()
    r.ready_at = vn("23:00")
    use(day, mine(r))
    assert (day.w._daily.summary(vn("07:00") + timedelta(seconds=sec), {}) == []) is waits
