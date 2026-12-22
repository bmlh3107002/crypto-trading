"""ING-11, ING-12 (case 1-C24 … 1-C26): tin Fed, bảo trì hệ thống, lịch gỡ cặp."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from binance_gateway.errors import GatewayError
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, OfficialSource, SourceStatus
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.contracts.symbol_rules import parse_rules
from crypto_trading.ingestion.official_feed import OfficialFeed, news_jobs
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.ingestion.sources import fed_news
from crypto_trading.ingestion.sources.base import SourceError, SourceInvalid
from crypto_trading.ingestion.sources.fed_news import NewsItem, clean, parse_feed, published
from crypto_trading.storage.market_facts import RulesStore
from crypto_trading.storage.official import NewsStore
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_market_facts import BTC, INFO, MAIN, change

NOW = datetime(2026, 12, 22, 4, 30, tzinfo=UTC)
MIN, H = timedelta(minutes=1), timedelta(hours=1)
FED, SYS = OfficialSource.FED_NEWS, OfficialSource.BINANCE_STATUS
DATA = Path(__file__).parent / "data" / "official"
PRESS, SPEECHES = ((DATA / n).read_text() for n in ("fed_press.xml", "fed_speeches.xml"))


def pages(press: str = PRESS, speeches: str = SPEECHES):
    return dict(zip(fed_news.FEEDS, (press, speeches), strict=True)).__getitem__


# --- đọc RSS -------------------------------------------------------------------------------------

def test_real_feeds_hand_checked():
    got = fed_news.collect(pages(), NOW)
    assert len(got) == 6 and len({i.key for i in got}) == 6
    first = got[0]
    assert first.title == "Federal Reserve issues FOMC statement"
    assert first.published_at == datetime(2026, 12, 9, 19, tzinfo=UTC)
    assert first.url == ("https://www.federalreserve.gov/newsevents/pressreleases/"
                         "monetary20261209a.htm")
    assert got[2].title.startswith("Minutes of the Board's discount rate")  # &#39; → '
    assert got[3].title == "Bowman, Opening Remarks"


def test_same_article_in_both_feeds_once():
    assert len(fed_news.collect(pages(speeches=PRESS), NOW)) == 3


@pytest.mark.parametrize("text,code", [
    ("<html><body>Access Denied</body></html>", "FEED_BAD_FORMAT"), ("", "FEED_NOT_XML"),
    (PRESS[:-40], "FEED_NOT_XML"), ("<rss><channel></channel></rss>", "FEED_BAD_FORMAT"),
    ('<!DOCTYPE x [<!ENTITY a "b">]>' + "<rss/>", "FEED_DTD_FORBIDDEN"),
    ("<! doctype x><rss/>", "FEED_DTD_FORBIDDEN"),
    (PRESS.replace("<title>Federal Reserve issues FOMC statement</title>", "<title> </title>"),
     "FEED_BAD_ITEM"),
    ("<rss><channel><item><title>x</title></item></channel></rss>", "FEED_BAD_ITEM"),
    ("<rss><channel>" + "<item><title>x</title><guid>g</guid></item>" * 301 + "</channel></rss>",
     "FEED_BAD_FORMAT")])
def test_bad_feed_rejected_whole(text, code):
    with pytest.raises(SourceInvalid, match=f"^{code}$"):
        fed_news.collect(pages(press=text), NOW)


def test_content_is_cleaned_to_plain_text():
    assert clean("a <b>b</b>\u202e &lt;script&gt;x&lt;/script&gt;\x00\n c", 99) == "a b x c"
    assert clean("x" * 50, 10) == "x" * 10 and clean(None, 5) == ""


@pytest.mark.parametrize("link,url", [
    ("javascript:alert(1)", None), ("https://evil.example/", None),
    ("https://www.federalreserve.gov.evil.example/", None),
    ("https://www.federalreserve.gov/a.htm", "https://www.federalreserve.gov/a.htm")])
def test_only_fed_links_kept(link, url):
    feed = f"<rss><channel><item><title>t</title><link>{link}</link></item></channel></rss>"
    assert parse_feed(feed, NOW)[0].url == url


@pytest.mark.parametrize("raw,want", [
    ("Wed, 9 Dec 2026 19:00:00 GMT", datetime(2026, 12, 9, 19, tzinfo=UTC)),
    ("Wed, 9 Dec 2026 14:00:00 EST", datetime(2026, 12, 9, 19, tzinfo=UTC)),
    ("Wed, 9 Dec 2026 19:00:00 -0000", None), ("Wed, 9 Dec 2026 19:00:00", None),
    ("hôm qua", None), (None, None),
    ("Tue, 22 Dec 2026 04:35:00 GMT", NOW + 5 * MIN), ("Tue, 22 Dec 2026 04:35:01 GMT", None)])
def test_published_time_never_guessed(raw, want):
    assert published(raw, NOW) == want


# --- kho -----------------------------------------------------------------------------------------

def item(key="a", title="t", at: datetime | None = NOW - H) -> NewsItem:
    return NewsItem(key, title, "", None, at)


def test_store_edits_point_in_time_and_order(pg_repo):
    s = NewsStore(pg_repo)
    a, b, c = item("a"), item("b", at=NOW - 2 * H), item("c", at=None)  # c: không ghi giờ đăng
    assert s.write(FED, [a, b, c], NOW) == 3
    assert s.write(FED, [a, b, c], NOW + MIN) == 0
    assert s.write(FED, [item("a", at=NOW)], NOW + MIN) == 0  # chỉ đổi giờ đăng: không phải sửa bài
    assert s.write(FED, [item("a", "đã sửa")], NOW + H) == 1
    assert [x.key for x in s.latest(FED, as_of=NOW, limit=9)] == ["c", "a", "b"]
    assert s.latest(FED, as_of=NOW, limit=9)[1].title == "t"
    now = s.latest(FED, as_of=NOW + H, limit=2)
    assert [(x.key, x.title, x.revision) for x in now] == [("c", "t", 0), ("a", "đã sửa", 1)]
    assert s.latest(FED, as_of=NOW - MIN, limit=9) == []
    assert s.latest(SYS, as_of=NOW + H, limit=9) == []
    # Bài không ghi giờ đăng xếp theo lúc nhận, không nằm mãi trên đầu.
    s.write(FED, [item("d", at=NOW + H)], NOW + 2 * H)
    assert [x.key for x in s.latest(FED, as_of=NOW + 2 * H, limit=2)] == ["d", "c"]


# --- luồng nền + API -----------------------------------------------------------------------------

class Rig:
    """Feed thật, sàn giả, trang giả."""

    def __init__(self, repo):
        self.repo, self.now, self.answer, self.get = repo, NOW, False, pages()
        self.news = NewsStore(repo)
        self.feed = OfficialFeed(news_jobs(self.news, self, self, lambda: self.now),
                                 clock=lambda: self.now)
        self.info = INFO[MAIN]
        self.rules = RulesFeed({MAIN: self}, RulesStore(repo), (BTC, "ETHUSDT"),
                               clock=lambda: self.now)

    def system_maintenance(self):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def exchange_info(self):
        return self.info

    def api(self):
        cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
        app = create_app(self.repo, cfg, binance_env=BinanceEnv.TESTNET, official=self.feed,
                         rules_feed=self.rules, clock=lambda: self.now, disk_paths=())
        c = TestClient(app, base_url=URL, headers={"Origin": URL})
        c.post("/api/auth/login", json={"password": PASSWORD})
        return c


def test_maintenance_changes_recorded_once_each(pg_repo):
    r = Rig(pg_repo)
    c = r.api()

    def step(answer, after=MIN):
        r.now, r.answer = r.now + after, answer
        r.feed.run_due(SYS)
        b = c.get("/api/official/news").json()
        return b["maintenance"], b["maintenance_since"]
    assert c.get("/api/official/news").json()["maintenance"] is None  # chưa hỏi lần nào
    assert step(False) == (False, "2026-12-22T04:31:00Z")
    assert step(False)[1] == "2026-12-22T04:31:00Z"  # vẫn từ lúc đầu
    assert step(True) == (True, "2026-12-22T04:33:00Z")
    assert step(False) == (False, "2026-12-22T04:34:00Z")
    titles = [x.title for x in r.news.latest(SYS, as_of=r.now, limit=9)]
    assert titles == ["NORMAL", "MAINTENANCE", "NORMAL"]
    # Không hỏi được: 5 phút đầu còn tin số cũ, sau đó là chưa biết — không phải "bình thường".
    assert step(GatewayError("NETWORK_ERROR"))[0] is False
    r.now += 4 * MIN
    assert c.get("/api/official/news").json()["maintenance"] is False
    r.now += timedelta(seconds=1)
    assert c.get("/api/official/news").json()["maintenance"] is None
    v = next(v for v in r.feed.views() if v.source is SYS)
    assert (v.status, v.error) == (SourceStatus.STALE, "NETWORK_ERROR")


def test_status_retry_is_capped_at_five_minutes(pg_repo):
    r = Rig(pg_repo)
    r.answer = GatewayError("TIMEOUT")
    waits = []
    for _ in range(5):
        r.feed.run_due(SYS)
        at = r.feed._states[SYS].next_at
        waits.append((at - r.now) // MIN)
        r.now = at
    assert waits == [1, 2, 4, 5, 5]


def test_restart_keeps_unknown_until_asked_and_does_not_duplicate(pg_repo):
    r = Rig(pg_repo)
    r.feed.run_due(SYS)
    again = Rig(pg_repo)
    again.now = NOW + H
    assert again.api().get("/api/official/news").json()["maintenance"] is None
    again.feed.run_due(SYS)
    assert len(again.news.latest(SYS, as_of=again.now, limit=9)) == 1


def test_fed_news_api_and_dead_feed(pg_repo):
    r = Rig(pg_repo)
    c = r.api()
    assert c.get("/api/official/news").json()["fed_status"] == "MISSING"
    r.feed.run_due(FED)
    b = c.get("/api/official/news?limit=2").json()
    assert b["fed_status"] == "HEALTHY" and len(b["fed"]) == 2
    assert b["fed"][0]["title"] == "Bowman, Opening Remarks" and b["fed"][0]["edited"] is False

    def dead(_):
        raise SourceError("HTTP_503")
    r.get, r.now = dead, NOW + H + MIN
    r.feed = OfficialFeed(news_jobs(r.news, r, r, lambda: r.now), clock=lambda: r.now)
    r.feed.run_due(FED)
    b = r.api().get("/api/official/news").json()
    assert b["fed_status"] == "MISSING" and len(b["fed"]) == 6  # bài cũ vẫn xem được


def test_edited_article_is_marked(pg_repo):
    r = Rig(pg_repo)
    r.feed.run_due(FED)
    r.now += 10 * MIN
    r.get = pages(speeches=SPEECHES.replace("Bowman, Opening Remarks", "Bowman, Remarks"))
    r.feed.run_due(FED)
    fed = r.api().get("/api/official/news?limit=2").json()["fed"]
    assert [(x["title"], x["edited"]) for x in fed][0] == ("Bowman, Remarks", True)
    assert fed[1]["edited"] is False


def test_one_broken_feed_writes_nothing(pg_repo):
    r = Rig(pg_repo)
    r.get = pages(speeches="<html/>")
    assert not r.feed.run_due(FED)
    assert r.news.latest(FED, as_of=NOW, limit=9) == []


# --- lịch gỡ cặp ---------------------------------------------------------------------------------

def test_delist_read_from_delivery_date(pg_repo):
    r = Rig(pg_repo)

    def pair():  # đăng nhập lại mỗi lần: phiên hết hạn khi giờ giả nhảy 1 giờ
        body = r.api().get("/api/official/news").json()
        return next(p for p in body["pairs"] if p["symbol"] == BTC)
    assert (pair()["status"], pair()["delist_at"]) == ("MISSING", None)
    r.rules.run_due()
    assert (pair()["status"], pair()["delist_at"]) == ("HEALTHY", None)
    # Mốc thật của PNUTUSDT: 2026-12-16 11:30 UTC.
    r.info = change(INFO[MAIN], lambda s: s.update(deliveryDate=1797420600000))
    r.now += H
    r.rules.run_due()
    assert pair()["delist_at"] == "2026-12-16T11:30:00Z"
    assert parse_rules(r.info, "ETHUSDT").delist_at is None


@pytest.mark.parametrize("env", list(BinanceEnv))
def test_real_pairs_have_no_delist_date(env):
    assert all(parse_rules(INFO[env], s).delist_at is None for s in (BTC, "ETHUSDT"))


def test_requires_login(pg_repo):
    c = Rig(pg_repo).api()
    c.post("/api/auth/logout", json={})
    assert c.get("/api/official/news").status_code == 401
