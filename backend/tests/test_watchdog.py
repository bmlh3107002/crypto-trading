"""NTF-07, NTF-08 / DEC-54, DEC-56: canh app từ bên ngoài. Không gọi Telegram thật,
không cần Docker."""

from __future__ import annotations

import io
import json
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from crypto_trading.common.secrets import Secret
from crypto_trading.notify import texts
from crypto_trading.notify import watchdog as wd
from crypto_trading.notify.telegram import Outcome, TelegramClient
from crypto_trading.notify.watchdog import Down, Mark, Watchdog, probe
from crypto_trading.ops.logging import configure_logging
from tests.telegram_server import CHAT, TOKEN, error, fake_telegram
from tests.test_heartbeat import HEART
from tests.wording import content

T0 = datetime(2026, 12, 23, 6, 45, tzinfo=UTC)  # 13:45 giờ VN
OK = Outcome(message_id=1)


class Rig:
    """App giả theo lịch, Telegram giả theo kịch bản, đồng hồ do test đẩy."""

    def __init__(self, path, *answers: Outcome, telegram=True) -> None:
        self.now, self.t, self.app = T0, 0.0, None
        self.answers, self.sent, self.silent = list(answers), [], []
        self.path, self.telegram = path, telegram
        self.restart()

    def restart(self) -> None:
        self.dog = Watchdog(lambda: self.app, self if self.telegram else None, Mark(self.path),
                            "TESTNET", clock=lambda: self.now, mono=lambda: self.t)

    def send(self, text: str, *, silent: bool = False) -> Outcome:
        content(text)
        self.sent.append(text)
        self.silent.append(silent)
        return self.answers.pop(0) if self.answers else OK

    def ticks(self, n: int, app: Down | None) -> list[str]:
        self.app, before = app, len(self.sent)
        for _ in range(n):
            self.dog.tick()
            self.wait(30)
        return self.sent[before:]

    def wait(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.t += seconds


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path / "m.json")


def test_whole_group_stopped_then_started_again(rig):
    assert rig.ticks(3, None) == []
    assert rig.ticks(4, Down.NO_CONNECT) == []
    [down] = rig.ticks(1, Down.NO_CONNECT)
    assert down == (
        "🚨 APP KHÔNG PHẢN HỒI\n\n"
        "Từ khoảng 13:46, đã 2 phút.\n"
        "Bot không theo dõi thị trường trong lúc này.\n"
        "🔁 Nhắc lại mỗi 15 phút tới khi app chạy lại.\n\n"
        "🕒 13:48 · 23/12/2026 · Testnet")
    again = rig.ticks(200, Down.NO_CONNECT)  # 100 phút
    assert [m.splitlines()[2] for m in again] == [
        f"Từ khoảng 13:46, đã {t}." for t in ("17 phút", "32 phút", "47 phút", "1 giờ 2 phút",
                                              "1 giờ 17 phút", "1 giờ 32 phút")]
    assert {m.splitlines()[0] for m in again} == {"🚨 APP KHÔNG PHẢN HỒI"}
    assert rig.ticks(1, None) == []
    [up] = rig.ticks(1, None)
    assert up == (
        "✅ APP ĐÃ CHẠY LẠI\n\n"
        "Đã dừng từ khoảng 13:46 tới 15:29, 1 giờ 42 phút.\n"
        "👉 Xem bot đang chạy hay tạm dừng trên Dashboard.\n\n"
        "🕒 15:29 · 23/12/2026 · Testnet")
    assert rig.ticks(50, None) == []
    assert len(rig.ticks(5, Down.NO_CONNECT)) == 1  # lần dừng sau là sự việc mới


def test_every_way_to_die_reads_the_same(tmp_path):
    said = {Rig(tmp_path / f"{why}.json").ticks(5, why)[0] for why in Down}
    assert len(said) == 1


def test_reminders_only_while_still_down(rig):
    rig.ticks(5, Down.BACKEND)
    assert rig.ticks(29, Down.BACKEND) == [] and len(rig.ticks(1, Down.BACKEND)) == 1
    assert rig.ticks(29, Down.NO_CONNECT) == []  # đổi kiểu chết vẫn là một lần chết
    assert len(rig.ticks(2, None)) == 1 and rig.ticks(100, None) == []


def test_reminder_that_could_not_be_sent_is_tried_again(rig):
    rig.ticks(5, Down.BACKEND)
    rig.answers = [Outcome(error="CONNECT_FAILED"), Outcome(error="TIMEOUT", uncertain=True)]
    got = rig.ticks(34, Down.BACKEND)  # nhịp 30, 31, 33
    assert len(got) == 3 and [texts.UNSURE in m for m in got] == [False, False, True]
    assert rig.ticks(28, Down.BACKEND) == [] and len(rig.ticks(1, Down.BACKEND)) == 1


def test_back_up_message_does_not_wait_for_a_stuck_reminder(rig):
    rig.ticks(5, Down.BACKEND)
    rig.answers = [Outcome(error="RETRY_AFTER", wait=3600, uncertain=True)]
    assert len(rig.ticks(30, Down.BACKEND)) == 1
    [up] = rig.ticks(2, None)  # tin khác: gửi ngay, và chưa hề gửi lần nào nên không "có thể trùng"
    assert "CHẠY LẠI" in up and texts.UNSURE not in up


def test_clock_set_back_does_not_silence_reminders(rig):
    rig.ticks(5, Down.BACKEND)
    rig.now -= timedelta(hours=6)
    assert len(rig.ticks(1, Down.BACKEND)) == 1 and rig.ticks(29, Down.BACKEND) == []


def test_update_or_short_blip_is_silent(rig):
    for _ in range(20):
        assert rig.ticks(4, Down.NO_CONNECT) == [] and rig.ticks(1, None) == []


def test_one_good_answer_is_not_recovery(rig):
    rig.ticks(5, Down.BACKEND)
    for _ in range(10):  # khởi động lại liên tục: sống một nhịp rồi chết
        assert rig.ticks(1, None) == [] and rig.ticks(2, Down.BACKEND) == []
    assert "từ khoảng 13:45 tới" in rig.ticks(2, None)[0]  # vẫn là lần dừng đầu


def test_machine_sleep_restarts_the_count(rig):
    rig.ticks(4, Down.NO_CONNECT)
    rig.wait(3600)
    assert rig.ticks(4, Down.NO_CONNECT) == []
    [m] = rig.ticks(1, Down.NO_CONNECT)
    assert "Từ khoảng 14:47, đã 2 phút." in m  # không tính quãng máy ngủ
    rig.wait(3600)
    assert rig.ticks(4, Down.NO_CONNECT) == []  # vừa dậy: app cũng đang dậy, chưa nhắc
    assert len(rig.ticks(1, Down.NO_CONNECT)) == 1
    rig.ticks(1, None)
    rig.wait(3600)
    assert rig.ticks(1, None) == [] and len(rig.ticks(1, None)) == 1


def test_at_night_only_reminders_are_silent(rig):
    rig.now = datetime(2026, 12, 23, 23, 40, tzinfo=UTC)  # 06:40
    rig.ticks(5 + 60, Down.NO_CONNECT)
    rig.ticks(2, None)
    assert rig.silent == [False, True, False, False]  # 06:42, 06:57, 07:12, chạy lại


# --- khởi động lại --------------------------------------------------------------------------------

def test_restart_mid_outage_does_not_repeat(rig):
    rig.ticks(5, Down.NO_CONNECT)
    rig.restart()
    assert rig.ticks(29, Down.NO_CONNECT) == []
    assert len(rig.ticks(1, Down.NO_CONNECT)) == 1  # nhắc đúng 15 phút sau tin trước
    rig.restart()
    assert rig.ticks(20, Down.NO_CONNECT) == []
    rig.restart()
    [up] = rig.ticks(2, None)
    assert "từ khoảng 13:45" in up
    rig.restart()
    assert rig.ticks(10, None) == [] and not rig.path.exists()


def test_restart_before_it_was_sent_still_tells(rig):
    rig.answers = [Outcome(error="CONNECT_FAILED")]
    rig.ticks(5, Down.NO_CONNECT)
    rig.restart()
    assert len(rig.ticks(5, Down.NO_CONNECT)) == 1


def test_mark_from_the_previous_version_still_works(rig):
    rig.path.write_text('{"down_since": "2026-12-23T06:35:00+00:00"}')
    rig.restart()
    [m] = rig.ticks(12, Down.NO_CONNECT)
    assert "Từ khoảng 13:35, đã 15 phút." in m
    assert "từ khoảng 13:35" in rig.ticks(2, None)[0]


@pytest.mark.parametrize("raw", ["", "{", "[]", "{}", '{"down_since": 5}', '{"down_since": "x"}',
                                 '{"down_since": "2026-12-23T06:45:00"}', "\x00\x01",
                                 '{"down_since": "2026-12-23T06:45:00+00:00", "told_at": 5}',
                                 '{"down_since": "2026-12-23T06:45:00",'
                                 ' "told_at": "2026-12-23T06:45:00+00:00"}'])
def test_broken_mark_is_ignored(rig, raw):
    rig.path.write_text(raw)
    rig.restart()
    assert rig.ticks(2, None) == [] and len(rig.ticks(5, Down.BACKEND)) == 1


def test_unwritable_mark_does_not_repeat_while_running(tmp_path):
    rig = Rig(tmp_path / "khong-co" / "m.json")
    assert len(rig.ticks(34, Down.NO_CONNECT)) == 1
    assert len(rig.ticks(50, None)) == 1


# --- Telegram hỏng --------------------------------------------------------------------------------

def test_telegram_down_retries_until_told(rig):
    rig.answers = [Outcome(error="CONNECT_FAILED")] * 3
    assert rig.ticks(4, Down.NO_CONNECT) == []
    # Gửi ở nhịp 1, rồi chờ 30, 60, 120 giây.
    assert [len(rig.ticks(1, Down.NO_CONNECT)) for _ in range(10)] == [1, 1, 0, 1, 0, 0, 0, 1, 0, 0]
    assert len(rig.ticks(2, None)) == 1


def test_retry_gap_is_capped(rig):
    rig.answers = [Outcome(error="CONNECT_FAILED")] * 99
    rig.ticks(200, Down.NO_CONNECT)
    assert 20 <= len(rig.ticks(400, Down.NO_CONNECT)) <= 21  # 400 nhịp = 200 phút, mỗi 10 phút


def test_back_before_told_sends_nothing(rig):
    rig.answers = [Outcome(error="FORBIDDEN", uncertain=True)]
    rig.ticks(6, Down.NO_CONNECT)
    assert rig.ticks(20, None) == []
    # Lần dừng sau không phải chờ theo lần thử cũ.
    [m] = rig.ticks(5, Down.NO_CONNECT)
    assert texts.UNSURE not in m


def test_down_again_before_recovery_was_told(rig):
    rig.ticks(5, Down.NO_CONNECT)
    rig.answers = [Outcome(error="CONNECT_FAILED")] * 1
    assert len(rig.ticks(2, None)) == 1
    assert rig.ticks(20, Down.NO_CONNECT) == []  # người dùng vẫn đang nghĩ là app dừng: đúng
    [up] = rig.ticks(2, None)
    assert "từ khoảng 13:45" in up


def test_rate_limit_waits_as_told(rig):
    rig.answers = [Outcome(error="RATE_LIMITED", wait=300.0)]
    rig.ticks(5, Down.NO_CONNECT)
    assert rig.ticks(9, Down.NO_CONNECT) == []
    assert len(rig.ticks(1, Down.NO_CONNECT)) == 1


@pytest.mark.parametrize("code", ["AUTH_FAILED", "FORBIDDEN", "CHAT_NOT_FOUND", "BAD_REQUEST"])
def test_bad_token_or_chat_is_tried_hourly(rig, code):
    rig.answers = [Outcome(error=code)] * 9
    rig.ticks(5, Down.NO_CONNECT)
    assert rig.ticks(119, Down.NO_CONNECT) == [] and len(rig.ticks(1, Down.NO_CONNECT)) == 1


def test_unsure_delivery_is_repeated_and_says_so(rig):
    # Thà trùng còn hơn mất: thử tới khi Telegram xác nhận, thưa dần, và nói rõ là có thể trùng.
    rig.answers = [Outcome(error="HTTP_500", uncertain=True)] * 6
    got = rig.ticks(60, Down.NO_CONNECT)
    assert len(got) == 7 and texts.UNSURE not in got[0]
    assert all(content(m).endswith("\n" + texts.UNSURE) for m in got[1:])
    [up] = rig.ticks(2, None)
    assert texts.UNSURE not in up


def test_doubt_about_one_message_does_not_stick_to_the_next(rig):
    rig.answers = [Outcome(error="TIMEOUT", uncertain=True)]
    rig.ticks(6, Down.NO_CONNECT)
    [up] = rig.ticks(2, None)
    assert len(rig.sent) == 3 and texts.UNSURE not in up


def test_without_telegram_it_just_watches(tmp_path):
    rig = Rig(tmp_path / "m.json", telegram=False)
    assert rig.ticks(9, Down.NO_CONNECT) == [] and rig.ticks(9, None) == []


# --- khi nào được báo ra ngoài là "vẫn ổn" (DEC-57) -----------------------------------------------

def covered(rig, n, app):
    out = []
    for _ in range(n):
        rig.ticks(1, app)
        out.append(rig.dog.covered)
    return out


def test_outside_hears_nothing_until_the_user_was_told(rig):
    assert not rig.dog.covered and covered(rig, 2, None) == [True, True]
    rig.answers = [Outcome(error="CONNECT_FAILED")]
    # Chưa báo được qua Telegram thì đừng nói là ổn: để dịch vụ bên ngoài báo thay.
    assert covered(rig, 7, Down.BACKEND) == [False] * 5 + [True] * 2
    assert covered(rig, 1, None) == [True]


def test_outside_reports_the_app_when_there_is_no_telegram(tmp_path):
    rig = Rig(tmp_path / "m.json", telegram=False)
    assert covered(rig, 20, Down.BACKEND) == [False] * 20 and covered(rig, 1, None) == [True]


# --- hỏi app --------------------------------------------------------------------------------------

@contextmanager
def app(handle):
    seen, gone = [], threading.Event()

    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen.append((self.path, self.headers["Host"]))
            try:
                handle(self, gone)
            except OSError:
                pass

        def log_message(self, *_) -> None:
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.server_port}", seen
    finally:
        gone.set()
        s.shutdown()
        s.server_close()


def reply(status: int, body: bytes):
    def handle(h, _) -> None:
        h.send_response(status)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)
    return handle


GOOD = reply(200, b'{"status":"ok"}')


def test_probe_alive_uses_a_host_the_backend_accepts():
    with app(GOOD) as (url, seen):
        assert probe(url) is None
    assert seen == [("/api/health", "localhost")]


@pytest.mark.parametrize("status, body, want", [
    (502, b"<html>Bad Gateway</html>", Down.BACKEND), (503, b"", Down.BACKEND),
    (504, b"", Down.BACKEND), (400, b"Invalid host header", Down.ODD), (404, b"{}", Down.ODD),
    (302, b"", Down.ODD), (200, b"<html>web khac</html>", Down.ODD), (200, b"[]", Down.ODD),
    (200, b'{"status":"error"}', Down.ODD), (500, b'{"status":"ok"}', Down.ODD),
    (200, b" " * 9000 + b'{"status":"ok"}', Down.ODD),
])
def test_probe_bad_answers(status, body, want):
    with app(reply(status, body)) as (url, _):
        assert probe(url) is want


def test_probe_nothing_listening_or_cut():
    with app(GOOD) as (url, _):
        pass
    assert probe(url) is Down.NO_CONNECT
    with app(lambda h, _: h.connection.close()) as (url, _):
        assert probe(url) is Down.NO_CONNECT


def test_probe_never_hangs():
    def drip(h, gone) -> None:
        h.send_response(200)
        h.end_headers()
        while not gone.wait(0.03):
            h.wfile.write(b" ")
            h.wfile.flush()

    for handle in (lambda h, gone: gone.wait(5), drip):
        with app(handle) as (url, _):
            t = time.monotonic()
            assert probe(url, timeout=httpx.Timeout(0.3), max_time=0.4) is Down.NO_ANSWER
            assert time.monotonic() - t < 2


def test_probe_ignores_proxy_settings(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    with app(GOOD) as (url, _):
        assert probe(url) is None


# --- cả chương trình ------------------------------------------------------------------------------

def env(url: str, path, **more) -> dict[str, str]:
    return {"CT_WATCH_URL": url, "CT_WATCH_STATE": str(path), "CT_BINANCE_ENV": "TESTNET",
            "CT_TELEGRAM_BOT_TOKEN": TOKEN, "CT_TELEGRAM_CHAT_ID": CHAT, **more}


def test_main_end_to_end_with_fake_telegram(tmp_path, monkeypatch):
    stop = threading.Event()
    with fake_telegram() as tg:
        tg.script = [error(429, retry_after=1)]
        with app(GOOD) as (url, _):
            t = threading.Thread(target=wd.main, args=([], env(url, tmp_path / "m.json")), kwargs={
                "base_url": tg.url, "tick": 0.02, "stop": stop}, daemon=True)
            t.start()
            time.sleep(0.2)
            assert tg.got == []
        end = time.monotonic() + 10
        while len(tg.got) < 2 and time.monotonic() < end:
            time.sleep(0.02)
        time.sleep(0.2)
        stop.set()
        t.join(5)
        assert not t.is_alive()
    assert len(tg.got) == 2 and all("APP KHÔNG PHẢN HỒI" in x for x in tg.texts)
    assert {g["chat_id"] for g in tg.got} == {int(CHAT)}
    assert json.loads((tmp_path / "m.json").read_text())["down_since"]


def test_loop_survives_a_bug():
    stop, n = threading.Event(), []

    class Bad:
        def tick(self) -> None:
            n.append(1)
            if len(n) == 3:
                stop.set()
            raise RuntimeError("chuoi-la-chua-dang-ky")

    out = io.StringIO()
    configure_logging("INFO", out)
    wd.run(Bad(), stop, 0.0)
    assert len(n) == 3 and "chuoi-la" not in out.getvalue() and "RuntimeError" in out.getvalue()


def test_logs_never_hold_the_token(tmp_path):
    out = io.StringIO()
    configure_logging("DEBUG", out)
    with fake_telegram() as tg:
        tg.script = ["cut", error(401), error(500)]
        c = TelegramClient(Secret("telegram_bot_token", TOKEN), Secret("telegram_chat_id", CHAT),
                           base_url=tg.url)
        clock = iter(range(0, 10**6, 4000))
        dog = Watchdog(lambda: Down.NO_CONNECT, c, Mark(tmp_path / "m.json"), "TESTNET",
                       mono=lambda: float(next(clock)))
        for _ in range(9):
            dog.tick()
        assert len(tg.got) == 4
    assert "chưa gửi được tin" in out.getvalue() and TOKEN not in out.getvalue()


def test_check_command(tmp_path, capsys):
    with app(GOOD) as (url, _):
        assert wd.main(["--check"], env(url, tmp_path / "m")) == 0
        assert capsys.readouterr().out == ("App đang trả lời.\nTelegram: đã cài.\n"
                                           "Dịch vụ bên ngoài: chưa cài.\n")
        for got, code, said in ((None, 0, "đã nối."),
                                ("NOT_FOUND", 1, "KHÔNG nối được (NOT_FOUND)")):
            e = env(url, tmp_path / "m", CT_HEARTBEAT_URL=HEART)
            assert wd.main(["--check"], e, ping=lambda u, got=got: got) == code
            out = capsys.readouterr().out
            assert f"Dịch vụ bên ngoài: {said}" in out and HEART[-12:] not in out
        e = env(url, tmp_path / "m", CT_HEARTBEAT_URL="https://x.vn/a")
        assert wd.main(["--check"], e) == 1
        out = capsys.readouterr().out
        assert "SAI địa chỉ" in out and "x.vn" not in out
        assert wd.main(["--check"], env(url, tmp_path / "m", CT_TELEGRAM_CHAT_ID="")) == 1
        assert "chưa cài xong (NO_CHAT_ID)" in capsys.readouterr().out
    assert wd.main(["--check"], env(url, tmp_path / "m")) == 1
    said = capsys.readouterr()
    assert "KHÔNG trả lời (NO_CONNECT)" in said.out and TOKEN not in said.out + said.err


@pytest.mark.parametrize("url", ["", "ftp://x", "host:8090"])
def test_missing_url_is_refused(tmp_path, url, capsys):
    assert wd.main([], env(url, tmp_path / "m")) == 2
    assert "CT_WATCH_URL" in capsys.readouterr().err


@pytest.mark.parametrize("url,called", [(HEART, True), ("", False), ("https://x.vn/bi-mat", False)])
def test_main_calls_outside_only_with_a_good_address(tmp_path, url, called):
    stop, got = threading.Event(), []
    threading.Timer(0.3, stop.set).start()
    with app(GOOD) as (local, _):
        assert wd.main([], env(local, tmp_path / "m", CT_HEARTBEAT_URL=url), tick=0.01, stop=stop,
                       ping=lambda u: got.append(u.reveal())) == 0
    assert got == ([HEART] if called else [])  # một lần, rồi 5 phút sau mới gọi tiếp


def test_uncovered_app_death_is_not_reported_as_fine():
    stop, beats = threading.Event(), []

    class Dog:
        n, covered = 0, True

        def tick(self) -> None:
            self.n += 1
            self.covered = self.n != 2
            if self.n == 3:
                stop.set()

    dog = Dog()

    class Heart:
        def beat(self) -> None:
            beats.append(dog.n)

    wd.run(dog, stop, 0.0, Heart())
    assert beats == [1, 3]


def test_broken_watch_stops_calling_outside():
    stop, n, beats = threading.Event(), [], []

    class Bad:
        covered = True

        def tick(self) -> None:
            n.append(1)
            if len(n) == 3:
                stop.set()
            raise RuntimeError

    class Heart:
        def beat(self) -> None:
            beats.append(1)

    wd.run(Bad(), stop, 0.0, Heart())
    assert len(n) == 3 and beats == []


def test_runs_without_token(tmp_path):
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    e = env("http://127.0.0.1:9", tmp_path / "m", CT_TELEGRAM_BOT_TOKEN="", CT_TELEGRAM_CHAT_ID="")
    assert wd.main([], e, base_url="http://127.0.0.1:9", tick=0.01, stop=stop) == 0
