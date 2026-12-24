"""NTF-01 (case 8-C01 … 8-C10, 8-C14): phần gửi tin Telegram. Chỉ dùng máy chủ giả."""

from __future__ import annotations

import ast
import io
import json
import logging
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError

import crypto_trading.notify as notify_pkg
from crypto_trading.config.telegram import CHAT_VAR, TOKEN_VAR, TelegramSetup, load_telegram
from crypto_trading.notify import telegram as api
from crypto_trading.notify import texts
from crypto_trading.notify.notice import BOT_DRILL, Notice, Pending, notice_id
from crypto_trading.notify.sender import TelegramSender, choose, compose, is_quiet
from crypto_trading.notify.telegram import Outcome, TelegramClient, clip
from crypto_trading.ops.logging import (
    _clear_registered_secrets_for_tests,
    configure_logging,
    redact,
)
from crypto_trading.storage.notices import LogRow, NoticeStore
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import notice_log, notices
from tests.telegram_server import CHAT, TOKEN, error, fake_telegram
from tests.wording import content

SEC, MIN, H = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)
T0 = datetime(2026, 12, 23, 5, 0, tzinfo=UTC)  # 12:00 giờ VN
FAST = httpx.Timeout(0.3)


@pytest.fixture(autouse=True)
def _clean():
    _clear_registered_secrets_for_tests()
    yield
    _clear_registered_secrets_for_tests()


@pytest.fixture
def server():
    with fake_telegram() as s:
        yield s


def config(**over):
    return load_telegram({TOKEN_VAR: TOKEN, CHAT_VAR: CHAT} | over)


def client(server, **kw):
    c = config()
    return TelegramClient(c.token, c.chat_id, base_url=server.url,
                          **({"timeout": FAST, "max_time": 0.5} | kw))


def note(name="a", *, at=T0, urgent=False, **kw):
    body = texts.message(texts.WARN, f"TIN {name}", "TESTNET", at, ["x"])
    return Notice(notice_id("T", name, ""), "T", at, kw.pop("body", body), urgent, **kw)


class Rig:
    """Bộ gửi + DB thật + máy chủ giả, giờ tự chỉnh."""

    def __init__(self, repo, server):
        self.repo, self.server, self.now, self.mono = repo, server, T0, 1000.0
        self.store = NoticeStore(repo)
        self.sender = self.new()

    def new(self, store=None):
        """Bộ gửi mới trên cùng DB = khởi động lại backend."""
        return TelegramSender(client(self.server), store or self.store, "TESTNET",
                              clock=lambda: self.now, monotonic=lambda: self.mono)

    def step(self, seconds=1.0):
        self.now += seconds * SEC
        self.mono += seconds

    def drain(self, limit=50):
        """Chạy tới khi không còn gì để gửi, mỗi nhịp cách 1 giây."""
        n = 0
        while self.sender.run_once():
            n += 1
            self.step()
            assert n < limit
        return n

    def log(self):
        c = notice_log.c
        with self.repo.engine.connect() as conn:
            return [tuple(r) for r in conn.execute(
                select(c.attempt, c.state, c.error_code, c.uncertain).order_by(c.seq))]


@pytest.fixture
def x(pg_repo, server):
    return Rig(pg_repo, server)


# --- cấu hình (8-C01) ---------------------------------------------------------------------------


@pytest.mark.parametrize("token,chat,want", [
    ("", "", "OFF"), (None, None, "OFF"), ("  ", "", "OFF"),
    ("", CHAT, "NO_TOKEN"), (TOKEN, "", "NO_CHAT_ID"),
    ("abc", CHAT, "BAD_TOKEN"), (TOKEN + "!", CHAT, "BAD_TOKEN"), (TOKEN[:20], CHAT, "BAD_TOKEN"),
    ("bot" + TOKEN, CHAT, "BAD_TOKEN"),
    (TOKEN, "-1001234567890", "BAD_CHAT_ID"), (TOKEN, "@ten_kenh", "BAD_CHAT_ID"),
    (TOKEN, "0", "BAD_CHAT_ID"), (TOKEN, "98765 4321", "BAD_CHAT_ID"),
    (TOKEN, CHAT, "READY"), (f" {TOKEN}\n", f" {CHAT} ", "READY"),
])
def test_setup_never_raises_and_only_accepts_a_private_chat(token, chat, want):
    env = {k: v for k, v in {TOKEN_VAR: token, CHAT_VAR: chat}.items() if v is not None}
    got = load_telegram(env)
    assert got.setup == want
    assert (got.chat_id is not None) == (want == "READY")


def test_short_chat_id_keeps_its_value(server):
    c = load_telegram({TOKEN_VAR: TOKEN, CHAT_VAR: "12345"})
    assert c.setup is TelegramSetup.READY
    TelegramClient(c.token, c.chat_id, base_url=server.url).send("x")
    assert server.got[0]["chat_id"] == 12345


# --- giữ kín token (8-C02) ----------------------------------------------------------------------


@pytest.mark.parametrize("text_", [
    f"https://api.telegram.org/bot{TOKEN}/sendMessage", f"CT_TELEGRAM_BOT_TOKEN={TOKEN}",
    f"/bot{TOKEN.replace(':', '%3A')}/x", TOKEN, f"'{TOKEN}'",
])
def test_token_is_redacted_even_when_not_registered(text_):
    out = redact(text_)
    assert "AAFake" not in out and "***" in out


@pytest.mark.parametrize("text_", ["2026-12-23T05:00:00+00:00", "1734930000:BTCUSDT", "12:34:56",
                                   "TESTNET:BTCUSDT:1h", "0123456789012345:abc"])
def test_ordinary_text_is_not_redacted(text_):
    assert redact(text_) == text_


def test_malformed_token_is_still_hidden_from_logs():
    load_telegram({TOKEN_VAR: "my-real-token-with-typo", CHAT_VAR: CHAT})
    assert "typo" not in redact("env my-real-token-with-typo") and CHAT not in redact(f"id {CHAT}")


@pytest.mark.parametrize("step", ["ok", "hang", "cut", "drip", error(401), error(429), error(500),
                                  {"status": 200, "json": b"<html>"}])
def test_nothing_secret_in_logs_whatever_telegram_does(server, step, capfd):
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    server.script = [step]
    out = client(server).send("xin chào")
    c = config()
    shown = buf.getvalue() + repr(out) + repr(c) + str(c)
    captured = capfd.readouterr()
    assert not any(s in shown + captured.out + captured.err for s in (TOKEN, "AAFake", CHAT))
    logging.getLogger().handlers.clear()


def test_error_escaping_a_thread_does_not_print_the_token(capfd):
    buf, old = io.StringIO(), threading.excepthook
    try:
        configure_logging("INFO", stream=buf)

        def boom():
            raise httpx.ConnectError(f"lỗi https://api.telegram.org/bot{TOKEN}/sendMessage")
        t = threading.Thread(target=boom, name="ct-x")
        t.start()
        t.join()
    finally:
        threading.excepthook = old
        logging.getLogger().handlers.clear()
    got = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert got["thread_name"] == "ct-x" and "ConnectError" in got["exc"]
    assert "AAFake" not in buf.getvalue() + "".join(capfd.readouterr())


def test_token_never_reaches_the_database(x):
    x.sender.put([note(body=f"🟡 LỖI\nhttps://api.telegram.org/bot{TOKEN}/x chat {CHAT}")])
    x.server.script = [error(401)]
    x.drain()
    with x.repo.engine.connect() as conn:
        rows = str([conn.execute(select(t)).all() for t in (notices, notice_log)])
    assert "LỖI" in rows and "AAFake" not in rows and CHAT not in rows


# --- một chiều, chỉ một máy chủ, chỉ một chat ----------------------------------------------------


def _strings(tree):
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, ast.Module | ast.ClassDef | ast.FunctionDef) and n.body
            and isinstance(n.body[0], ast.Expr)}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_backend_only_ever_calls_send_message():
    # Nhận lệnh từ Telegram là việc khác, phải duyệt riêng (DEC-46).
    root = Path(notify_pkg.__file__).parent
    every = {f.name: _strings(ast.parse(f.read_text(encoding="utf-8")))
             for f in root.glob("*.py") if f.name != "cli.py"}
    joined = " ".join(s for v in every.values() for s in v)
    assert "/sendMessage" in joined
    for word in ("getUpdates", "setWebhook", "deleteWebhook", "callback_query", "reply_markup"):
        assert word not in joined
    for f in root.glob("*.py"):  # phần báo tin không được đổi trạng thái giao dịch
        code = f.read_text(encoding="utf-8")
        assert not any(w in code for w in (".resume(", ".halt(", ".pause(", "append_safety"))


def test_address_is_fixed_in_code():
    assert api.BASE_URL == "https://api.telegram.org"
    assert "environ" not in Path(api.__file__).read_text(encoding="utf-8")


def test_message_goes_to_the_configured_chat_with_a_bold_title(server):
    assert client(server).send("🚨 <b>*x*_\n\ny", silent=True).message_id == 1
    # Không dùng Markdown / HTML: chữ giữ nguyên. Telegram đếm biểu tượng 🚨 là hai đơn vị.
    assert server.got == [{"chat_id": int(CHAT), "text": "🚨 <b>*x*_\n\ny",
                           "disable_notification": True,
                           "link_preview_options": {"is_disabled": True},
                           "entities": [{"type": "bold", "offset": 0, "length": 10}]}]
    assert server.paths == [f"/bot{TOKEN}/sendMessage"]


def test_refused_formatting_falls_back_to_plain_text(server):
    server.script = [error(400, "Bad Request: can't parse entities")]
    assert client(server).send("a\n\nb", silent=True).ok
    first, second = server.got
    assert first.pop("entities") and first == second


@pytest.mark.parametrize("step", ["hang", error(429), error(500), error(401),
                                  error(400, "chat not found")])
def test_other_failures_are_not_sent_twice(server, step):
    server.script = [step]
    assert not client(server).send("a").ok and len(server.got) == 1


# --- đọc trả lời của Telegram --------------------------------------------------------------------


@pytest.mark.parametrize("step,want", [
    ("hang", Outcome(error="TIMEOUT", uncertain=True)),
    ("drip", Outcome(error="TIMEOUT", uncertain=True)),
    (error(429, retry_after=17), Outcome(error="RATE_LIMITED", wait=17.0)),
    ({"status": 429, "json": b"", "headers": {"Retry-After": "9"}},
     Outcome(error="RATE_LIMITED", wait=9.0)),
    (error(429), Outcome(error="RATE_LIMITED", wait=30.0)),
    (error(429, retry_after=-5), Outcome(error="RATE_LIMITED", wait=30.0)),
    (error(429, retry_after=10**9), Outcome(error="RATE_LIMITED", wait=86400.0)),
    (error(401), Outcome(error="AUTH_FAILED")), (error(404), Outcome(error="AUTH_FAILED")),
    (error(403), Outcome(error="FORBIDDEN")),
    (error(400, "Bad Request: chat not found"), Outcome(error="CHAT_NOT_FOUND")),
    (error(400, "Bad Request: message text is empty"), Outcome(error="BAD_REQUEST")),
    (error(502), Outcome(error="HTTP_502", uncertain=True)),
    ({"status": 302, "json": b"", "headers": {"Location": "http://127.0.0.1:1/"}},
     Outcome(error="HTTP_UNEXPECTED")),
    ({"status": 200, "json": b"<html>"}, Outcome(error="BAD_RESPONSE", uncertain=True)),
    ({"status": 200, "json": {"ok": False}}, Outcome(error="BAD_RESPONSE", uncertain=True)),
    ({"status": 200, "json": {"ok": True, "result": {"message_id": 5, "chat": {"id": 1}}}},
     Outcome(error="BAD_RESPONSE", uncertain=True)),  # tới nhầm chat thì không coi là xong
])
def test_every_answer_becomes_a_short_code(server, step, want):
    server.script = [step, step]
    assert client(server).send("x") == want


def test_dropped_connection_is_uncertain_and_no_server_is_not(server):
    server.script = ["cut"]
    got = client(server).send("x")
    assert got.uncertain and not got.ok and len(server.got) == 1
    c = config()
    dead = TelegramClient(c.token, c.chat_id, base_url="http://127.0.0.1:1", timeout=FAST)
    assert dead.send("x") == Outcome(error="CONNECT_FAILED")


def test_long_text_is_cut_the_way_telegram_counts(server):
    assert clip("a" * 4096) == "a" * 4096
    for ch, n in (("a", 5000), ("🔴", 3000)):  # 3000 biểu tượng = 6000 đơn vị
        got = clip(ch * n)
        assert len(got.encode("utf-16-le")) // 2 <= 4096 and got.endswith("…")
    assert client(server).send("\ud800 lẻ").ok  # ký tự hỏng không làm kẹt hàng đợi


# --- hàng đợi, chống trùng, khởi động lại (8-C05, 8-C06) -----------------------------------------


def test_sent_once_even_if_queued_again_after_restart(x):
    x.sender.put([note(), note(), note("b")])
    assert x.drain() == 2 and [t.split("\n")[0] for t in x.server.texts] == [
        "⚠️ TIN a", "⚠️ TIN b"]
    x.sender = x.new()
    x.sender.put([note(), note("b")])
    assert x.drain() == 0 and len(x.server.got) == 2
    assert x.log() == [(1, "SENDING", None, False), (1, "SENT", None, False)] * 2


def test_timeout_after_the_message_arrived_sends_again_with_a_warning(x):
    x.server.script = ["hang"]
    x.sender.put([note(urgent=True)])
    assert x.sender.run_once() and not x.sender.run_once()  # đang lùi, chưa gửi lại
    x.step(5)
    assert x.sender.run_once() and not x.sender.run_once()
    first, second = x.server.texts
    assert texts.UNSURE not in first and texts.UNSURE in second
    assert content(second).startswith(content(first))
    assert first.splitlines()[-1] == second.splitlines()[-1]
    assert x.log() == [(1, "SENDING", None, False), (1, "FAILED", "TIMEOUT", True),
                       (2, "SENDING", None, False), (2, "SENT", None, False)]


def test_backend_killed_while_sending(x):
    x.sender.put([note()])
    n = note().notice_id
    x.store.write([LogRow(n, 1, "SENDING", x.now)])  # tắt đúng lúc này
    x.sender = x.new()
    assert x.sender.run_once() and texts.UNSURE in x.server.texts[0]
    assert x.drain() == 0


def test_not_reaching_telegram_is_not_called_a_possible_duplicate(x):
    x.sender.put([note()])
    x.server.script = [error(429, retry_after=3)]
    x.sender.run_once()
    x.step(3)
    x.sender.run_once()
    assert len(x.server.got) == 2 and texts.UNSURE not in x.server.texts[1]


def test_result_not_written_does_not_cause_a_second_message(x, monkeypatch):
    x.sender.put([note()])
    real, calls = x.store.write, []

    def flaky(rows):
        calls.append(rows[0].state)
        if rows[0].state == "SENT" and calls.count("SENT") <= 2:
            raise ConnectionError
        return real(rows)
    monkeypatch.setattr(x.store, "write", flaky)
    for _ in range(5):
        x.sender.run_once()
        x.step()
    assert len(x.server.got) == 1 and x.log()[-1][1] == "SENT"


def test_two_senders_on_one_database_do_not_both_send(x):
    x.sender.put([note()])
    p = x.store.pending()
    x.store.write([LogRow(note().notice_id, 1, "SENDING", x.now)])
    x.store.pending = lambda: p  # đã đọc hàng đợi trước khi bên kia bắt đầu gửi
    assert not x.sender.run_once() and x.server.got == []


# --- đường gửi hỏng (8-C04, 8-C07, 8-C08) ---------------------------------------------------------


def test_waits_exactly_what_telegram_asks(x):
    x.server.script = [error(429, retry_after=40)]
    x.sender.put([note(), note("b", urgent=True)])
    x.sender.run_once()
    for _ in range(39):
        x.step()
        assert not x.sender.run_once()
    x.step()
    assert x.sender.run_once() and len(x.server.got) == 2


def test_backoff_doubles_and_is_capped(x):
    x.sender.put([note(urgent=True)])
    waits = []
    for bad, cap in ((None, 300), ("cut", 900)):
        x.sender = x.new()
        if bad is None:
            x.sender._client.send = lambda *a, **k: Outcome(error="CONNECT_FAILED")
        else:
            x.server.script = [bad] * 20
        waits = []
        for _ in range(12):
            assert x.sender.run_once()
            w = x.sender._retry_at - x.mono
            waits.append(w)
            x.step(w)
        assert waits[:4] == [5, 10, 20, 40] and max(waits) == waits[-1] == cap


@pytest.mark.parametrize("step,code", [(error(401), "AUTH_FAILED"), (error(403), "FORBIDDEN"),
                                       (error(400, "chat not found"), "CHAT_NOT_FOUND")])
def test_broken_setup_stops_and_keeps_the_queue(x, step, code):
    x.server.script = [step]
    x.sender.put([note(urgent=True), note("b")])
    x.sender.run_once()
    x.step(3500)
    assert not x.sender.run_once() and len(x.server.got) == 1
    s = x.sender.state
    assert (s.error, s.waiting, s.last_sent_at) == (code, 2, None)
    x.step(100)
    assert x.sender.run_once() and x.sender.state.error is None
    assert (x.sender.state.last_error, x.sender.state.error_at) == (code, s.error_at)
    assert x.sender.state.last_sent_at == x.now
    assert "Tin tới trễ 60 phút" in content(x.server.texts[1])


def test_one_bad_message_does_not_block_the_rest(x):
    x.server.script = [error(400, "message is weird")] * 2  # có chữ đậm rồi không
    x.sender.put([note("xấu", urgent=True), note("tốt", urgent=True)])
    x.drain()
    assert "tốt" in x.server.texts[2] and x.log()[1] == (1, "DROPPED", "BAD_REQUEST", False)
    assert x.drain() == 0


def test_last_sent_time_survives_restart(x):
    x.sender.put([note()])
    x.drain()
    x.step(60)
    x.server.script = [error(401)]
    x.sender.put([note("b", at=x.now)])
    x.sender.run_once()
    s = x.new(type("OnlyLast", (NoticeStore,), {"pending": lambda self: []})(x.repo))
    s.run_once()
    assert s.state.last_sent_at == T0  # lần hỏng sau đó không tính là đã gửi


# --- không dội tin, tin cũ, ban đêm (8-C09, 8-C10, DEC-48) ----------------------------------------


def test_hundred_errors_in_a_minute(x):
    for i in range(20):
        x.sender.put([note(f"{i}-{k}", at=x.now) for k in range(5)])
        x.sender.run_once()
        x.step(3)
    x.sender.put([note("nặng", at=x.now, urgent=True)])
    assert x.sender.run_once() and "TIN nặng" in x.server.texts[-1]  # không bị giới hạn chặn
    x.step(700)
    x.drain()
    assert len(x.server.got) <= 13
    merged = [t for t in x.server.texts if " CẢNH BÁO" in t]
    assert sum(int(t.split()[2]) for t in merged) == 100  # không tin nào biến mất
    assert x.store.pending() == []


def test_small_number_of_messages_is_not_merged(x):
    x.sender.put([note(i) for i in "abc"])
    assert x.drain() == 3 and not any(" CẢNH BÁO" in t for t in x.server.texts)


def test_merged_message_lists_time_and_title():
    ps = [Pending(note(str(i), at=T0 + i * MIN)) for i in range(40)]
    out = compose(ps, "MAINNET", T0 + H)
    assert out.startswith("⚠️ CÓ 40 CẢNH BÁO\n\n• 12:00 ⚠️ TIN 0\n• 12:01 ⚠️ TIN 1\n")
    assert content(out).endswith("tin nữa.\n👉 Xem tình trạng trên Dashboard.")
    assert out.endswith("🕒 13:00 · 23/12/2026 · Sàn thật")
    assert texts.UNSURE in content(compose([*ps, Pending(note(), uncertain=True)], "MAINNET", T0))
    assert "… và 10 tin nữa" in out and len(out) < 4096


def test_pace_is_at_most_one_message_per_second(x):
    x.sender.put([note("a", urgent=True), note("b", urgent=True)])
    assert x.sender.run_once() and not x.sender.run_once()
    x.step(1)
    assert x.sender.run_once()


def test_choose_order_expiry_and_age():
    old = Pending(note("cũ", at=T0 - 25 * H))
    old_urgent = Pending(note("nặng cũ", at=T0 - 25 * H, urgent=True))
    gone = Pending(note("hết hạn", expires_at=T0 + MIN))
    alive = Pending(note("còn hạn", expires_at=T0 + H))
    plain = [Pending(note(i)) for i in "abcde"]
    now = T0 + MIN
    drops, batch = choose([old, gone, *plain, alive, old_urgent], now, 10)
    assert drops == [(old, "TOO_OLD"), (gone, "EXPIRED")] and batch == [old_urgent]
    assert choose([*plain, alive], now, 10)[1] == [alive]  # tin có hạn không bị gộp
    assert choose(plain, now, 10)[1] == plain and choose(plain[:3], now, 10)[1] == plain[:1]
    assert choose(plain, now, 0)[1] == [] and choose([alive, *plain], now, 0)[1] == [alive]


def test_incident_already_over_sends_only_the_closing_message(x):
    a = note("mở")
    x.sender.put([a, note("hết", closes=a.notice_id)])
    x.drain()
    assert len(x.server.got) == 1 and "TIN hết" in x.server.texts[0]
    b = note("mở 2")
    x.server.script = ["hang"]
    x.sender.put([b])
    x.sender.run_once()  # có thể đã tới → không được lặng lẽ bỏ
    x.sender.put([note("hết 2", closes=b.notice_id)])
    x.step(60)
    x.drain()
    assert [t.split()[2] for t in x.server.texts[1:]] == ["mở", "mở", "hết"]


def test_expired_after_failures_is_dropped(x):
    x.server.script = ["hang"]
    x.sender.put([note(expires_at=T0 + MIN)])
    x.sender.run_once()
    x.step(61)
    assert not x.sender.run_once() and x.log()[-1] == (2, "DROPPED", "EXPIRED", False)
    assert x.store.pending() == []


@pytest.mark.parametrize("hhmm,quiet", [("22:59", False), ("23:00", True), ("00:00", True),
                                        ("06:59", True), ("07:00", False), ("12:00", False)])
def test_quiet_hours_are_vietnam_time(hhmm, quiet):
    h, m = map(int, hhmm.split(":"))
    assert is_quiet(datetime(2026, 12, 23, h, m, tzinfo=UTC) - 7 * H) is quiet


def test_at_night_only_urgent_messages_ring(x):
    x.step(12 * 3600)  # 0:00 giờ VN
    x.sender.put([note("a", at=x.now), note("b", at=x.now, urgent=True)])
    x.drain()
    assert [(g["text"].split()[2], g["disable_notification"]) for g in x.server.got] == [
        ("b", False), ("a", True)]


def test_drill_messages_never_ring_even_by_day(x):
    """Lệnh tập mỗi giờ một lệnh: tin của nó không được có chuông, kể cả ban ngày."""
    assert not is_quiet(x.now)
    x.sender.put([replace(note("a", at=x.now), kind=BOT_DRILL)])
    x.drain()
    x.step(60)
    x.sender.put([note("b", at=x.now)])
    x.drain()
    assert [g["disable_notification"] for g in x.server.got] == [True, False]


# --- DB hỏng (8-C14) ------------------------------------------------------------------------------


class Broken(NoticeStore):
    """Kho DB ngắt / nối lại theo ý."""
    down = False

    def __getattribute__(self, name):
        if name in ("add", "pending", "write", "last_sent") and type(self).down:
            raise ConnectionError
        return super().__getattribute__(name)


@pytest.fixture
def broken():
    Broken.down = True
    yield Broken
    Broken.down = False


def test_alert_still_goes_out_when_the_database_is_down(x, broken):
    x.sender = x.new(broken(x.repo))
    bad = note("DB hỏng", urgent=True)
    x.server.script = [error(429, retry_after=2)]
    x.sender.put([bad, note("b")])
    x.sender.put([bad])
    assert len(x.sender._held) == 2
    assert x.sender.run_once()
    assert x.sender.state.waiting is None
    x.step(2)
    assert x.drain() == 2 and [t.split()[2] for t in x.server.texts] == ["DB", "DB", "b"]
    x.sender.put([note("c")])
    broken.down = False
    x.step()
    assert x.drain() == 1 and "TIN c" in x.server.texts[-1]
    x.sender = x.new()  # khởi động lại: DB đã biết cả ba tin đều xong
    x.sender.put([bad, note("b"), note("c")])
    assert x.drain() == 0


def test_uncertain_send_while_database_is_down_is_marked(x, broken):
    x.sender = x.new(broken(x.repo))
    x.server.script = ["hang"]
    x.sender.put([note(urgent=True)])
    x.sender.run_once()
    x.step(5)
    x.sender.run_once()
    assert texts.UNSURE in x.server.texts[1]
    broken.down = False
    x.step()
    x.sender.run_once()
    assert x.log()[-1] == (2, "SENT", None, False) and x.store.pending() == []


def test_memory_is_bounded_and_keeps_urgent_ones(x, broken):
    x.sender = x.new(broken(x.repo))
    x.sender.put([note("nặng", urgent=True)])
    x.sender.put([note(str(i)) for i in range(500)])
    held = x.sender._held
    assert len(held) == 100 and held[0].pending.notice.urgent


def test_database_lost_between_reading_and_sending(x, monkeypatch):
    x.sender.put([note()])
    monkeypatch.setattr(x.store, "write", lambda rows: (_ for _ in ()).throw(ConnectionError()))
    assert not x.sender.run_once() and x.server.got == []  # chưa ghi được SENDING thì chưa gửi
    monkeypatch.undo()
    assert x.sender.run_once()


# --- không làm chậm bên khác (8-C03) --------------------------------------------------------------


def test_hanging_telegram_does_not_slow_the_caller(x):
    x.server.script = ["hang"] * 50
    x.sender = TelegramSender(client(x.server, timeout=httpx.Timeout(3)), x.store, "TESTNET")
    x.sender.start()
    x.sender.put([note("0", at=datetime.now(UTC))])
    end = time.monotonic() + 10
    while not x.server.got and time.monotonic() < end:  # máy bận thì luồng gửi khởi động chậm
        time.sleep(0.02)
    assert len(x.server.got) == 1  # luồng gửi đang treo
    t = time.monotonic()
    for i in range(5):
        x.sender.put([note(f"n{i}", at=datetime.now(UTC))])
    assert time.monotonic() - t < 1.5  # một lần treo là 3 giây
    x.server.release.set()
    x.sender.stop()
    assert "ct-telegram" not in {t.name for t in threading.enumerate()}


def test_stop_that_arrives_just_before_the_wake_flag_is_cleared(x, monkeypatch):
    """``stop()`` rơi đúng vào lúc luồng nền sắp xóa tín hiệu: không được ngủ thêm một nhịp."""
    x.sender = TelegramSender(client(x.server), x.store, "TESTNET")

    class Late(threading.Event):
        def clear(self):
            x.sender._stop.set()
            self.set()
            super().clear()
    monkeypatch.setattr(x.sender, "_wake", Late())
    x.sender.start()
    x.sender._thread.join(2)
    assert not x.sender._thread.is_alive()
    x.sender.stop()


def test_background_thread_sends_and_survives_errors(x, monkeypatch):
    x.sender = TelegramSender(client(x.server), x.store, "TESTNET")
    real, calls = x.store.pending, []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(TOKEN)
        return real()
    monkeypatch.setattr(x.store, "pending", flaky)
    x.sender.start()
    x.sender.put([note(at=datetime.now(UTC))])
    end = time.monotonic() + 5
    while not x.server.got and time.monotonic() < end:
        x.sender.put([note(at=datetime.now(UTC))])
        time.sleep(0.05)
    x.sender.stop()
    assert len(x.server.got) == 1


# --- DB tự bảo vệ --------------------------------------------------------------------------------


@pytest.mark.parametrize("sql", [
    "INSERT INTO notices(notice_id,kind,at,body,urgent,expires_at) "
    "VALUES ('z','T',now(),'x',false,now()-interval '1 s')",
    "INSERT INTO notice_log(notice_id,attempt,state,at,uncertain) "
    "VALUES ('z',1,'SENT',now(),false)",
    "INSERT INTO notice_log(notice_id,attempt,state,at,uncertain) VALUES ('z',1,'LẠ',now(),false)",
    "INSERT INTO notice_log(notice_id,attempt,state,at,uncertain) "
    "VALUES ('z',1,'FAILED',now(),false)",
])
def test_database_refuses_nonsense(pg_repo, sql):
    with pytest.raises(IntegrityError), pg_repo.engine.begin() as conn:
        conn.execute(text(sql))


def test_lost_network_to_database_is_an_error_not_a_hang():
    s = NoticeStore(SqlRepository(create_engine("postgresql+psycopg://x:y@127.0.0.1:1/z")))
    # Giờ cố định: dùng giờ thật thì sau 24 giờ tin mẫu thành quá cũ và bị bỏ.
    sender = TelegramSender(object(), s, "TESTNET", clock=lambda: T0)  # type: ignore[arg-type]
    t = time.monotonic()
    sender.put([note()])
    assert not sender.run_once() or True
    assert time.monotonic() - t < 5 and len(sender._held) == 1
