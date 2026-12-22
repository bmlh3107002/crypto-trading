"""ING-05/07: giá sống — kiểm tin, trạng thái theo giờ sàn, đánh thức nạp nến, 418 → HALT."""

from __future__ import annotations

import copy
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.api.main import build_monitors
from crypto_trading.common.enums import BinanceEnv, SafetyState, SourceStatus, Timeframe
from crypto_trading.common.time import from_epoch_ms
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.config.binance import endpoints_for
from crypto_trading.ingestion.live import MAX_LAG, LiveFeed, LivePrices
from crypto_trading.safety.supervisor import SafetySupervisor
from tests.test_auth import HASH, PASSWORD, URL

# Tin thật từ fstream.binance.com, lấy 2026-12-22.
DEPTH = {"e": "depthUpdate", "E": 1797911876005, "T": 1797911876004, "s": "BTCUSDT",
         "b": [["45795.40", "1.399"], ["45795.30", "0.006"]], "a": [["45795.50", "4.160"]]}
MARK = {"e": "markPriceUpdate", "E": 1797911736000, "s": "BTCUSDT", "p": "45816.40000000",
        "ap": "45816.40000000", "P": "45725.84485459", "i": "45841.91130435", "r": "0.00005894",
        "T": 1797926400000, "st": 1}
KLINE = {"e": "kline", "E": 1797911735594, "s": "BTCUSDT", "k": {
    "t": 1797908400000, "T": 1797911999999, "s": "BTCUSDT", "i": "1h", "o": "45450.60",
    "c": "45816.40", "h": "45872.00", "l": "45413.00", "v": "10263.542", "n": 246614, "x": False,
    "q": "468762838.90180", "V": "5495.258", "Q": "250993197.20170", "B": "0"}}
D, M, K = "btcusdt@depth5@500ms", "btcusdt@markPrice@1s", "btcusdt@kline_1h"
OK, STALE, MISSING = SourceStatus.HEALTHY, SourceStatus.STALE, SourceStatus.MISSING
SYM = ("BTCUSDT", "ETHUSDT")


class Now:
    def __init__(self, ms):
        self.t = from_epoch_ms(ms)

    def __call__(self):
        return self.t


def prices(ms=1797911736000, **kw):
    now = Now(ms)
    return LivePrices(SYM, clock=now, **kw), now


def put(msg, path, value):
    m = copy.deepcopy(msg)
    x = m
    for p in path[:-1]:
        x = x[p]
    x[path[-1]] = value
    return m


def test_real_messages_hand_checked():
    p, _ = prices(1797911876005)
    p.handle(D, DEPTH)
    q, st = p.quote("BTCUSDT")
    assert st is OK and (q.bid, q.ask) == (Decimal("45795.40"), Decimal("45795.50"))
    # (0,10 / 45795,45) × 10.000 = 0,021836…
    assert round(q.spread_bps, 6) == Decimal("0.021836")
    p, _ = prices()
    p.handle(M, MARK)
    p.handle(K, KLINE)
    m, _ = p.mark("BTCUSDT")
    assert m.mark == Decimal("45816.4") and m.funding_rate == Decimal("0.00005894")
    assert m.next_funding_at.isoformat() == "2026-12-22T08:00:00+00:00"
    b, st = p.bar("BTCUSDT", Timeframe.H1)
    assert st is OK and (b.close, b.volume) == (Decimal("45816.40"), Decimal("10263.542"))
    assert p.bar("BTCUSDT", Timeframe.H4) == (None, MISSING)
    assert p.quote("ETHUSDT") == (None, MISSING)


@pytest.mark.parametrize("stream,msg", [
    (D, put(DEPTH, ["b"], [])), (D, put(DEPTH, ["b", 0, 0], "45795.50")),  # rỗng, bid = ask
    (D, put(DEPTH, ["b", 0, 0], "99999")), (D, put(DEPTH, ["a", 0, 0], "0")),
    (D, put(DEPTH, ["a", 0, 0], "NaN")), (D, put(DEPTH, ["a", 0, 0], 45795.5)),
    (D, put(DEPTH, ["s"], "ETHUSDT")), ("dogeusdt@depth5@500ms", put(DEPTH, ["s"], "DOGEUSDT")),
    (D, put(DEPTH, ["E"], "1797911876005")), (D, {}),
    (M, put(MARK, ["p"], "-1")), (M, put(MARK, ["r"], "Infinity")), (M, put(MARK, ["T"], None)),
    (K, put(KLINE, ["k", "h"], "1")), (K, put(KLINE, ["k", "i"], "4h")),
    (K, put(KLINE, ["k", "s"], "ETHUSDT")), (K, put(KLINE, ["k", "t"], 1797908400001)),
    (K, put(KLINE, ["k", "x"], "true")), (K, put(KLINE, ["k"], None))])
def test_bad_message_rejected_keeps_previous(stream, msg):
    p, _ = prices()
    for s, m in ((D, DEPTH), (M, MARK), (K, KLINE)):
        p.handle(s, m)
    before = dict(p._last)
    with pytest.raises(ValueError):
        p.handle(stream, msg)
    assert p._last == before and p.dropped == 1


def test_negative_funding_and_zero_volume_are_valid():
    p, _ = prices()
    p.handle(M, put(MARK, ["r"], "-0.00310000"))
    p.handle(K, put(KLINE, ["k", "v"], "0"))
    assert p.mark("BTCUSDT")[0].funding_rate == Decimal("-0.0031")
    assert p.bar("BTCUSDT", Timeframe.H1)[0].volume == 0


def test_status_from_exchange_time():
    p, now = prices(1797911876005)
    p.handle(D, DEPTH)
    now.t += MAX_LAG
    assert p.quote("BTCUSDT")[1] is OK
    now.t += timedelta(milliseconds=1)
    assert p.quote("BTCUSDT")[1] is STALE and p.quote("BTCUSDT")[0] is not None
    p.handle(D, DEPTH)  # sàn phát lại tin cũ: nhận được tin nhưng dữ liệu vẫn CŨ
    assert p.quote("BTCUSDT")[1] is STALE
    now.t -= 3 * MAX_LAG  # giờ máy chậm xa sàn → cũng không coi là khỏe
    assert p.quote("BTCUSDT")[1] is STALE


def test_only_fresh_quotes_count_as_spread():
    seen = []
    p, now = prices(1797911876005, on_quote=lambda s, q: seen.append(s))
    wide = put(DEPTH, ["a", 0, 0], "45900")
    now.t += MAX_LAG + timedelta(milliseconds=1)
    p.handle(D, wide)
    assert p.wide_spread("BTCUSDT") is None and p.quote("BTCUSDT")[1] is STALE and seen == []
    now.t = from_epoch_ms(1797911876005)
    p.handle(D, wide)
    assert p.wide_spread("BTCUSDT").until is None and p.wide_spread("ETHUSDT") is None
    assert seen == ["BTCUSDT"]


def test_out_of_order_ignored():
    p, _ = prices(1797911876005)
    p.handle(D, DEPTH)
    old = put(put(DEPTH, ["E"], DEPTH["E"] - 1), ["b", 0, 0], "1")
    p.handle(D, old)
    assert p.quote("BTCUSDT")[0].bid == Decimal("45795.40")


def test_finished_bar_is_no_longer_running():
    p, now = prices()
    p.handle(K, KLINE)
    now.t = from_epoch_ms(1797912000000)  # đúng giờ đóng
    assert p.bar("BTCUSDT", Timeframe.H1) == (None, MISSING)


def test_closed_bar_wakes_candle_feed_only_when_closed():
    kicks = []
    p, _ = prices(on_bar_closed=lambda: kicks.append(1))
    p.handle(K, KLINE)
    assert kicks == []
    p.handle(K, put(KLINE, ["k", "x"], True))
    assert kicks == [1]


@pytest.mark.parametrize("benv", list(BinanceEnv))
def test_wiring_mainnet_ws_kick_and_ban(benv, sqlite_file_repo):
    safety = SafetySupervisor(sqlite_file_repo, "safety-1")
    m = build_monitors({}, benv, safety, timedelta(seconds=1), sqlite_file_repo)
    candles, live = m.candles, m.live
    assert live.prices._on_quote == m.spread.add
    assert m.positioning._source.base_url == "https://fapi.binance.com"  # luôn sàn thật
    assert m.positioning._source.guard is candles._source.guard
    assert m.volatility._source.base_url == "https://fapi.binance.com"
    assert m.volatility._source.guard is candles._source.guard
    # Bộ lọc: luôn có sàn đặt lệnh + sàn lấy dữ liệu, đúng địa chỉ từng sàn.
    urls = {e: c.base_url for e, c in m.rules._sources.items()}
    assert urls == {e: endpoints_for(e).futures_rest for e in {benv, BinanceEnv.MAINNET}}
    pub, mkt = live.streams
    assert pub.url.startswith("wss://fstream.binance.com/public/stream?streams=btcusdt@depth5")
    assert mkt.url.startswith("wss://fstream.binance.com/market/stream?streams=")
    assert len(pub.streams) == 2 and len(mkt.streams) == 8
    live.prices._on_bar_closed()
    assert candles._wake.is_set()
    mkt._on_ban()  # 418 ở WebSocket → HALT + REST cùng host ngừng gửi
    assert safety.state is SafetyState.HALTED and safety.last().reason_code == "IP_BANNED"
    assert candles._source.guard.banned


def test_live_api(sqlite_file_repo):
    p, now = prices()
    for s, m in ((M, MARK), (K, KLINE)):
        p.handle(s, m)
    feed = LiveFeed("wss://fstream.binance.com", p)
    feed.start = feed.stop = lambda: None
    feed.streams[0].state = SimpleNamespace(error="STREAM_SILENT")
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    get = {"symbol": "BTCUSDT", "timeframe": "1h"}
    app = create_app(sqlite_file_repo, cfg, binance_env="TESTNET", live_feed=feed)
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get("/api/market/live", params=get).status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        v = c.get("/api/market/live", params=get).json()
        assert c.get("/api/market/live", params=get | {"symbol": "X"}).status_code == 422
    assert v["env"] == "MAINNET" and v["quote"] is None and v["quote_status"] == "MISSING"
    assert v["mark"]["mark"] == "45816.40000000" and v["mark_status"] == "HEALTHY"
    assert v["bar"]["close"] == "45816.40" and v["errors"] == ["public:STREAM_SILENT"]
    app = create_app(sqlite_file_repo, cfg, binance_env="TESTNET")
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        c.post("/api/auth/login", json={"password": PASSWORD})
        v = c.get("/api/market/live", params=get).json()
    assert v["errors"] == ["DISABLED"] and v["bar_status"] == "MISSING"


def test_live_api_quote_sides(sqlite_file_repo):
    p, _ = prices(1797911876005)
    p.handle(D, DEPTH)
    feed = LiveFeed("wss://fstream.binance.com", p)
    feed.start = feed.stop = lambda: None
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(sqlite_file_repo, cfg, binance_env="TESTNET", live_feed=feed)
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        c.post("/api/auth/login", json={"password": PASSWORD})
        v = c.get("/api/market/live", params={"symbol": "BTCUSDT", "timeframe": "1h"}).json()
    assert (v["quote"]["bid"], v["quote"]["ask"]) == ("45795.40", "45795.50")  # mua < bán
    assert v["quote"]["spread_bps"] == "0.022" and v["errors"] == []
