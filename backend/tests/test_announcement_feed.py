"""ING-11, DEC-18: nghe kênh thông báo của Binance suốt ngày. Sàn giả, giờ giả, DB thật."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from binance_gateway.announcements import Announcement, AnnouncementError, Heard
from binance_gateway.errors import IpBannedError
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, OfficialSource
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ingestion.announcement_feed import (
    ALIVE,
    MAX_WAITING,
    SESSION,
    STEADY,
    AnnouncementFeed,
    AnnouncementStatus,
    AnnouncementView,
    to_item,
)
from crypto_trading.ingestion.sources.fed_news import NewsItem
from crypto_trading.orchestrator.events import EventType
from crypto_trading.orchestrator.handlers import build_handlers
from crypto_trading.orchestrator.replay import replay
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.official import NewsStore
from tests.test_auth import HASH, PASSWORD, URL

ST = AnnouncementStatus
NEWS = OfficialSource.BINANCE_NEWS
NOW = datetime(2026, 12, 25, 3, tzinfo=UTC)
SEC, MIN, H = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)


def ann(title="Futures Maintenance", at=NOW - MIN, catalog="Maintenance Updates", body="b",
        catalog_id=157) -> Announcement:
    return Announcement(catalog_id, catalog, int(at.timestamp() * 1000), title, body)


# --- một thông báo -------------------------------------------------------------------------------

def test_item_is_plain_text_and_never_has_a_made_up_link():
    i = to_item(ann(" <b>Notice</b> of\u202e &lt;script&gt;x ", body="<p>a</p> b", catalog=" X "),
                NOW)
    assert (i.title, i.summary, i.category, i.url, i.published_at) == (
        "Notice of x", "a b", "X", None, NOW - MIN)
    long = to_item(ann("t" * 900, body="b" * 9000, catalog="c" * 900), NOW)
    assert (len(long.title), len(long.summary), len(long.category)) == (500, 2000, 100)
    assert to_item(ann("<b></b>"), NOW) is None
    assert to_item(ann(catalog="<i>"), NOW).category is None


def test_same_notice_same_key_and_different_ones_differ():
    a = to_item(ann(), NOW).key
    assert a == to_item(ann(body="khác"), NOW + H).key and len(a) == 40
    others = [ann("Khác"), ann(at=NOW - 2 * MIN), ann(catalog_id=161)]
    assert len({a, *(to_item(x, NOW).key for x in others)}) == 4


@pytest.mark.parametrize("ms,want", [
    (int((NOW + 5 * MIN).timestamp() * 1000), NOW + 5 * MIN),
    (int((NOW + 5 * MIN).timestamp() * 1000) + 1000, None), (10**18, None), (10**30, None)])
def test_impossible_publish_time_is_left_empty(ms, want):
    assert to_item(Announcement(1, "c", ms, "t", ""), NOW).published_at == want


# --- nghe, đứt, nối lại --------------------------------------------------------------------------

class Rig:
    """``script``: mỗi lần nối là một hàm nhận (rig, on_news, beat), hoặc một lỗi để ném ra."""

    def __init__(self, store, *script):
        self.now, self.store, self.script = NOW, store, list(script)
        self.ok, self.db_ok, self.synced, self.seconds, self.closed = True, True, 0, [], 0
        self.bad: AssertionError | None = None
        self.feed = AnnouncementFeed(self.listen, self, allowed=lambda: self.ok,
                                     sync_time=self.sync, clock=lambda: self.now,
                                     close=lambda: setattr(self, "closed", self.closed + 1))

    def sync(self):
        self.synced += 1

    def write(self, source, items, now):
        if not self.db_ok:
            raise ConnectionError("DB")
        return self.store.write(source, items, now)

    def listen(self, *, seconds, on_news, beat):
        self.seconds.append(seconds)
        x = self.script.pop(0)
        if isinstance(x, Exception):
            raise x
        try:
            return x(self, on_news, beat)
        except AssertionError as e:  # luồng nền nuốt mọi lỗi: giữ lại để ``go`` báo đỏ
            self.bad = e
            raise

    def go(self, **after):
        self.now += timedelta(**after)
        self.feed.run_due()
        if self.bad is not None:
            raise self.bad
        return self.feed.view()

    @property
    def tries(self):
        return len(self.seconds)

    def saved(self):
        return [(x.title, x.category, x.available_at)
                for x in self.store.latest(NEWS, as_of=self.now, limit=99)]


class Memory:
    """Kho trong bộ nhớ cho các test không cần DB."""

    def __init__(self):
        self.rows: list[tuple[NewsItem, datetime]] = []

    def write(self, source, items, now):
        assert source is NEWS
        self.rows += [(i, now) for i in items]
        return len(items)


ALIVE_ONCE = Heard(pongs=1)
LOST = AnnouncementError("ConnectionClosedError")


def steady(length, then=LOST):
    """Nghe được ``length`` rồi ``then`` (lỗi, hoặc ``None`` = hết giờ)."""
    def run(r, on_news, beat):
        assert beat(ALIVE_ONCE)
        r.now += length
        assert beat(ALIVE_ONCE)
        if then is not None:
            raise then
    return run


def test_listening_and_saving(pg_repo):
    seen = []

    def run(r, on_news, beat):
        beat(Heard())
        seen.append(r.feed.view())  # chưa có lần đáp nào: chưa gọi là đang nghe
        beat(ALIVE_ONCE)
        r.now += 5 * MIN
        on_news(ann())
        beat(ALIVE_ONCE)
        seen.append(r.feed.view())
    r = Rig(NewsStore(pg_repo), run)
    assert r.feed.view() == AnnouncementView(ST.WAITING_KEY)
    r.go()
    assert seen == [AnnouncementView(ST.CONNECTING), AnnouncementView(ST.LISTENING, NOW)]
    assert r.saved() == [("Futures Maintenance", "Maintenance Updates", NOW + 5 * MIN)]
    assert r.synced == 1 and r.seconds == [SESSION.total_seconds()] and SESSION < 24 * H


def test_sent_twice_is_stored_once(pg_repo):
    def run(r, on_news, beat):
        on_news(ann())
        r.now += MIN
        on_news(ann())
    r = Rig(NewsStore(pg_repo), run)
    r.go()
    assert len(r.saved()) == 1


def test_planned_end_reconnects_at_once():
    r = Rig(Memory(), steady(SESSION, None), steady(MIN, None))
    assert r.go().status is ST.CONNECTING
    r.go(seconds=5)
    assert r.tries == 2


def test_failures_back_off_up_to_an_hour_and_never_hammer():
    r = Rig(Memory(), *[LOST] * 9)
    waits, last = [], r.now
    assert r.go() == AnnouncementView(ST.DOWN, None, "ConnectionClosedError")
    while r.tries < 9:
        tries = r.tries
        r.go(seconds=5)
        if r.tries > tries:
            waits.append((r.now - last).total_seconds())
            last = r.now
    assert waits == [60, 120, 240, 480, 960, 1920, 3600, 3600]


def test_short_lived_connections_count_as_failures_but_long_ones_do_not():
    r = Rig(Memory(), LOST, LOST, steady(STEADY - SEC), steady(STEADY), steady(STEADY), LOST)
    r.go()
    r.go(seconds=60)
    r.go(seconds=120)  # nối được nhưng đứt sớm: lần hỏng thứ ba, lùi 240 giây
    r.go(seconds=239)
    assert r.tries == 3
    r.go(seconds=1)
    assert r.tries == 4  # nghe đủ lâu: tính lại từ đầu, lùi 60 giây
    r.go(seconds=59)
    assert r.tries == 4
    r.go(seconds=1)
    assert r.tries == 5


def test_any_failure_keeps_the_thread_alive_and_hides_details():
    r = Rig(Memory(), IpBannedError("IP_BANNED"), ValueError("wss://…signature=abc"),
            AnnouncementError("X" * 200))
    assert r.go().error == "IP_BANNED"
    assert r.go(hours=1).error == "ValueError"
    assert r.go(hours=1).error == "X" * 64


def test_clock_sync_failure_means_no_connection():
    r = Rig(Memory())
    r.feed._sync = lambda: (_ for _ in ()).throw(ConnectionError("mạng"))
    assert r.go() == AnnouncementView(ST.DOWN, None, "ConnectionError") and r.tries == 0


# --- khóa ----------------------------------------------------------------------------------------

def test_nothing_is_opened_before_the_key_is_checked():
    r = Rig(Memory(), steady(MIN, None))
    r.ok = False
    assert r.go().status is ST.WAITING_KEY and r.tries == r.synced == 0
    r.ok = True
    r.go(seconds=5)
    assert r.tries == 1


def test_key_turning_unsafe_ends_the_connection():
    def run(r, on_news, beat):
        assert beat(ALIVE_ONCE) is True
        r.ok = False
        assert beat(ALIVE_ONCE) is False
    r = Rig(Memory(), run)
    r.go()
    assert r.go(seconds=5).status is ST.WAITING_KEY and r.tries == 1


# --- trạng thái lúc đọc --------------------------------------------------------------------------

def test_silence_is_never_shown_as_listening():
    """Máy ngủ hoặc luồng chết: không ai gọi ``beat`` nữa."""
    seen = []

    def run(r, on_news, beat):
        beat(ALIVE_ONCE)
        for dt in (ALIVE, SEC, -H):
            r.now += dt
            seen.append(r.feed.view())
    Rig(Memory(), run).go()
    ok, late, back = seen
    assert ok == AnnouncementView(ST.LISTENING, NOW)
    assert late == back == AnnouncementView(ST.DOWN, None, "NO_BEAT")


def test_since_starts_again_after_a_break():
    seen = []

    def again(r, on_news, beat):
        beat(ALIVE_ONCE)
        seen.append(r.feed.view().since)
    r = Rig(Memory(), steady(H), again)
    assert r.go().since is None
    r.go(minutes=1)
    assert seen == [NOW + H + MIN]


# --- DB hỏng -------------------------------------------------------------------------------------

def test_notice_survives_a_broken_database(pg_repo):
    seen = []

    def run(r, on_news, beat):
        r.db_ok = False
        on_news(ann("A"))
        on_news(ann("B"))
        seen.append(r.feed.view().unsaved)
        r.db_ok = True
        r.now += 9 * SEC
        beat(ALIVE_ONCE)  # chưa tới lúc thử lại
        seen.append(r.feed.view().unsaved)
        r.now += SEC
        beat(ALIVE_ONCE)
        seen.append(r.feed.view().unsaved)
    r = Rig(NewsStore(pg_repo), run)
    r.go()
    assert seen == [2, 2, 0]
    # Lúc biết = lúc ghi được, không ghi lùi: nếu lùi thì ``ct-replay`` lệch.
    assert {x[2] for x in r.saved()} == {NOW + 10 * SEC} and len(r.saved()) == 2


def test_saved_even_when_the_connection_is_already_gone():
    def run(r, on_news, beat):
        r.db_ok = False
        on_news(ann())
        raise LOST
    r = Rig(Memory(), run)
    assert r.go().unsaved == 1
    r.db_ok = True
    v = r.go(seconds=10)  # còn đang lùi, chưa nối lại
    assert (v.unsaved, v.status, r.tries, len(r.store.rows)) == (0, ST.DOWN, 1, 1)


def test_waiting_list_is_bounded_and_drops_the_oldest():
    def run(r, on_news, beat):
        r.db_ok = False
        for i in range(MAX_WAITING + 2):
            on_news(ann(f"t{i}"))
        r.db_ok = True
        r.now += MIN
        beat(ALIVE_ONCE)
    r = Rig(Memory(), run)
    r.go()
    titles = [i.title for i, _ in r.store.rows]
    assert len(titles) == MAX_WAITING and titles[0] == "t2" and titles[-1] == f"t{MAX_WAITING + 1}"


def test_notice_goes_to_the_event_log_and_replay_agrees(pg_repo):
    """Kể cả khi ghi muộn vì DB hỏng: bộ quét đã chạy qua lúc nhận."""
    log_ = EventLogStore(pg_repo)

    def run(r, on_news, beat):
        r.db_ok = False
        on_news(ann())
        r.now += 2 * H
        log_.scan(r.now)
        r.db_ok = True
        r.now += MIN
        beat(ALIVE_ONCE)
    r = Rig(NewsStore(pg_repo), run)
    r.go()
    [e] = log_.scan(r.now + MIN)
    assert (e.event_type, e.known_at) == (EventType.NEWS_PUBLISHED, NOW + 2 * H + MIN)
    assert e.subject.startswith("BINANCE_NEWS:") and e.occurred_at == NOW - MIN
    assert replay(pg_repo, build_handlers(pg_repo), now=r.now + H).problems == []


# --- luồng thật ----------------------------------------------------------------------------------

def test_thread_starts_once_stops_fast_and_closes():
    up = threading.Event()

    def run(r, on_news, beat):
        while beat(ALIVE_ONCE):
            up.set()
            time.sleep(0.01)
    r = Rig(Memory(), run)
    r.feed.start()
    r.feed.start()
    assert up.wait(3) and r.tries == 1
    began = time.monotonic()
    r.feed.stop()
    assert time.monotonic() - began < 1 and r.closed == 1
    assert not any(t.name == "ct-announcements" for t in threading.enumerate())


# --- API -----------------------------------------------------------------------------------------

def get(repo, feed, now):
    cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    c = TestClient(create_app(repo, cfg, binance_env=BinanceEnv.TESTNET, clock=lambda: now,
                              disk_paths=(), announcements=feed), base_url=URL)
    assert c.post("/api/auth/login", json={"password": PASSWORD},
                  headers={"Origin": URL}).status_code in (200, 204)
    d = c.get("/api/official/news").json()
    return d["binance_feed"], d["binance"], d["fed"]


def test_api_shows_the_notices_and_the_state(pg_repo):
    got = []

    def run(r, on_news, beat):
        beat(ALIVE_ONCE)
        for i in range(22):
            on_news(ann(f"t{i}", at=NOW - (30 - i) * MIN))
        got.append(get(pg_repo, r.feed, r.now))
    Rig(NewsStore(pg_repo), run).go()
    [(feed, items, fed)] = got
    assert feed == {"status": "LISTENING", "since": "2026-12-25T03:00:00Z", "error": None,
                    "unsaved": 0}
    assert len(items) == 20 and fed == []  # không lẫn vào tin Fed
    assert items[0] == {"title": "t21", "category": "Maintenance Updates",
                        "published_at": "2026-12-25T02:51:00Z",
                        "available_at": "2026-12-25T03:00:00Z"}


def test_api_without_a_key_says_off(pg_repo):
    feed, items, _ = get(pg_repo, None, NOW)
    assert feed == {"status": "OFF", "since": None, "error": None, "unsaved": 0} and items == []


def test_app_starts_and_stops_the_listener(pg_repo):
    up = threading.Event()

    def run(r, on_news, beat):
        while beat(ALIVE_ONCE):
            up.set()
            time.sleep(0.01)
    r = Rig(Memory(), run)
    cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    with TestClient(create_app(pg_repo, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=(),
                               announcements=r.feed), base_url=URL):
        assert up.wait(3)
    assert r.closed == 1 and r.tries == 1
