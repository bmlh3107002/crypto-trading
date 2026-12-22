"""ING-01..03: nến — kiểm tra, khử trùng, revision, nạp lịch sử, vá thiếu, point-in-time.

``FakeBinance`` trả nến như sàn thật: luôn kèm nến đang chạy, giá là chuỗi, theo trang.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import text

from crypto_trading.common.enums import BinanceEnv, SafetyState, Timeframe
from crypto_trading.common.time import from_epoch_ms, to_epoch_ms
from crypto_trading.contracts.candle import DELTAS, Candle, CandleFlag
from crypto_trading.ingestion import candle_sync, cli
from crypto_trading.ingestion.candle_sync import SyncError, sync_series
from crypto_trading.ingestion.candles import Series, plan_ingest
from crypto_trading.storage.candles import CandleStore

H = timedelta(hours=1)
T = datetime(2026, 12, 22, 5, 0, tzinfo=UTC)
S = Series(BinanceEnv.MAINNET, "BTCUSDT", Timeframe.H1)
# Dòng thật: fapi.binance.com BTCUSDT 1h, lấy 2026-12-22 (nến 01:00–02:00 UTC đã đóng).
REAL = [1797901200000, "45005.50", "45150.00", "44786.00", "45064.60", "7945.307", 1797904799999,
        "356950160.92830", 192816, "4272.447", "191965888.39110", "0"]


def row(t: datetime, close="100.5", tf=Timeframe.H1, **over):
    r = [to_epoch_ms(t), "100", "101", "99", close, "10", to_epoch_ms(t + DELTAS[tf]) - 1, "1000",
         5, "4", "400", "0"]
    for i, v in over.items():
        r[int(i[1:])] = v
    return r


def plan(rows, existing=None, *, server=T, at=T, backfill=False, s=S):
    return plan_ingest(rows, existing or {}, series=s, server_time=server, ingested_at=at,
                       backfill=backfill)


# --- hàm thuần -----------------------------------------------------------------------------------


def test_real_row_exact_digits():
    (c,) = plan([REAL]).candles
    assert c.open_time == datetime(2026, 12, 22, 1, tzinfo=UTC)
    assert c.close_time == datetime(2026, 12, 22, 2, tzinfo=UTC)
    assert (str(c.open), str(c.high), str(c.low), str(c.close)) == (
        "45005.50", "45150.00", "44786.00", "45064.60")
    assert c.volume == Decimal("7945.307") and c.quote_volume == Decimal("356950160.92830")
    assert c.trades == 192816 and c.taker_buy_volume == Decimal("4272.447")
    assert c.available_at == T and c.flags == frozenset()


def test_open_bar_skipped_by_server_time():  # 1-C01
    p = plan([row(T - H), row(T)], server=T)
    assert [c.open_time for c in p.candles] == [T - H]  # đóng đúng lúc server_time → nhận
    assert p.not_closed == 1 and p.quarantine == []
    assert plan([row(T - H)], server=T - timedelta(milliseconds=1)).candles == []


def test_fast_local_clock_does_not_accept_open_bar():  # 1-C11
    p = plan([row(T)], server=T + timedelta(minutes=30), at=T + timedelta(hours=9))
    assert p.candles == [] and p.not_closed == 1


def test_slow_local_clock_never_available_before_close():  # 1-C11
    (c,) = plan([row(T - H)], at=T - timedelta(minutes=5)).candles
    assert c.available_at == T == c.close_time


@pytest.mark.parametrize("bad,reason", [
    (row(T - H)[:11], "BAD_SHAPE"), ({"a": 1}, "BAD_SHAPE"), (None, "BAD_SHAPE"),
    (row(T - H, _0="1797901200000"), "BAD_TIME"), (row(T - H, _0=-5), "BAD_TIME"),
    (row(T - H, _0=to_epoch_ms(T - 3 * H) + 1), "MISALIGNED_TIME"),
    (row(T - H, _6=to_epoch_ms(T)), "BAD_CLOSE_TIME"),
    (row(T - H, _1=100.0), "BAD_NUMBER"), (row(T - H, _1="NaN"), "BAD_NUMBER"),
    (row(T - H, _2="Infinity"), "BAD_NUMBER"), (row(T - H, _4=""), "BAD_NUMBER"),
    (row(T - H, _8="5"), "BAD_NUMBER"), (row(T - H, _8=True), "BAD_NUMBER"),
    (row(T - H, _3="0"), "NON_POSITIVE_PRICE"), (row(T - H, _3="-1"), "NON_POSITIVE_PRICE"),
    (row(T - H, _5="-1"), "NEGATIVE_VOLUME"), (row(T - H, _8=-1), "NEGATIVE_VOLUME"),
    (row(T - H, _2="100.4"), "INVALID_OHLC"), (row(T - H, _3="100.1"), "INVALID_OHLC"),
    (row(T - H, _9="11"), "TAKER_EXCEEDS_VOLUME"), (row(T - H, _10="1001"),
                                                    "TAKER_EXCEEDS_VOLUME"),
])
def test_bad_rows_quarantined_good_kept(bad, reason):  # 1-C05
    p = plan([bad, row(T - 2 * H)])
    assert [q.reason for q in p.quarantine] == [reason]
    assert [c.open_time for c in p.candles] == [T - 2 * H]


def test_duplicates_and_conflicts():  # 1-C02, 1-C04
    p = plan([row(T - H), row(T - H, _1="100.00")])  # 100 và 100.00 là cùng giá trị
    assert len(p.candles) == 1 and p.duplicates == 1
    p = plan([row(T - H), row(T - H, close="100.6"), row(T - 2 * H)])
    assert [q.reason for q in p.quarantine] == ["CONFLICTING_DUPLICATE"] * 2
    assert [c.open_time for c in p.candles] == [T - 2 * H]


def test_revision():  # 1-C03
    (old,) = plan([row(T - H)], backfill=True).candles
    assert old.available_at == T and CandleFlag.BACKFILL in old.flags
    assert plan([row(T - H)], {T - H: old}).candles == []
    later = T + 3 * H
    (new,) = plan([row(T - H, close="100.7")], {T - H: old}, at=later, backfill=True).candles
    assert new.revision == 1 and new.flags == {CandleFlag.REVISED}
    assert new.available_at == later  # bản sửa không bao giờ được giả là đã biết từ trước


def test_zero_volume_flag():  # 1-C09
    r = row(T - H, _5="0", _7="0", _8=0, _9="0", _10="0")
    assert plan([r]).candles[0].flags == {CandleFlag.ZERO_VOLUME}


@pytest.mark.parametrize("tf,t,ok", [
    (Timeframe.H4, T.replace(hour=4), True), (Timeframe.H4, T.replace(hour=5), False),
    (Timeframe.D1, T.replace(hour=0), True), (Timeframe.D1, T.replace(hour=8), False)])
def test_alignment_h4_d1(tf, t, ok):
    p = plan([row(t, tf=tf)], server=T + timedelta(days=5), at=T + timedelta(days=5),
             s=Series(BinanceEnv.MAINNET, "BTCUSDT", tf))
    assert len(p.candles) == int(ok)


@pytest.mark.parametrize("over", [
    {"available_at": T - H}, {"open_time": T - H + timedelta(minutes=1)}, {"high": Decimal(1)},
    {"low": Decimal(0)}, {"volume": Decimal(-1)}, {"revision": 1}, {"symbol": "btc"},
    {"taker_buy_volume": Decimal(99)}])
def test_contract_rejects(over):
    (c,) = plan([row(T - H)]).candles
    with pytest.raises(ValidationError):
        c.model_copy(update=over)


# --- sàn giả + TimescaleDB thật -----------------------------------------------------------------


class FakeBinance:
    def __init__(self, now=T + timedelta(minutes=10), first=T - 50 * H, tf=Timeframe.H1):
        self.now, self.first, self.tf = now, first, tf
        self.absent: set[datetime] = set()
        self.override: dict[datetime, list] = {}
        self.calls: list[tuple[datetime, datetime]] = []
        self.fail_on_call: int | None = None

    def sync_time(self):
        return to_epoch_ms(self.now) if self.now else None

    def klines(self, symbol, interval, *, start_ms, end_ms, limit):
        self.calls.append((from_epoch_ms(start_ms), from_epoch_ms(end_ms)))
        if self.fail_on_call == len(self.calls):
            raise RuntimeError("đứt mạng")
        d, out, t = DELTAS[self.tf], [], max(self.first, from_epoch_ms(start_ms))
        while t <= min(from_epoch_ms(end_ms), self.now) and len(out) < limit:
            if t not in self.absent:
                out.append(self.override.get(t) or row(t, tf=self.tf))
            t += d
        return out


@pytest.fixture
def store(pg_repo):
    return CandleStore(pg_repo)


def sync(src, store, s=S, hours=20, at=None):
    return sync_series(src, store, s, history=timedelta(hours=hours),
                       clock=lambda: at or src.now)


def opens(store, s=S, as_of=T + timedelta(days=99)):
    return [c.open_time for c in store.read(s, as_of=as_of, limit=5000)]


def test_first_load_then_idempotent(store):
    src = FakeBinance()
    r = sync(src, store)
    assert r.accepted == 20 and r.complete and r.last_open == T - H
    assert opens(store) == [T - k * H for k in range(20, 0, -1)]
    r = sync(src, store)
    assert (r.accepted, r.duplicates, r.revised) == (0, 3, 0) and r.complete


def test_db_roundtrip_exact(store):
    store.ingest(S, [REAL], server_time=T, ingested_at=T, backfill=False)
    (c,) = store.read(S, as_of=T, limit=1)
    assert isinstance(c, Candle) and str(c.quote_volume) == "356950160.92830"
    assert c == plan([REAL]).candles[0]


def test_paging(store, monkeypatch):
    monkeypatch.setattr(candle_sync, "PAGE", 7)
    src = FakeBinance()
    r = sync(src, store)
    assert r.accepted == 20 and r.complete and len(src.calls) == 3


def test_interrupted_first_load_writes_nothing(store, monkeypatch):  # 1-C08
    monkeypatch.setattr(candle_sync, "PAGE", 7)
    src = FakeBinance()
    src.fail_on_call = 2
    with pytest.raises(RuntimeError):
        sync(src, store)
    assert store.bounds(S) is None
    src.fail_on_call = None
    assert sync(src, store).accepted == 20
    assert all(CandleFlag.BACKFILL in c.flags for c in store.read(S, as_of=T + H, limit=50))


def test_catch_up_after_downtime_is_not_backdated(store):  # 1-C07
    src = FakeBinance()
    sync(src, store)
    src.now = T + timedelta(hours=6, minutes=10)
    r = sync(src, store)
    assert r.accepted == 6 and r.complete
    # Lúc hệ thống tắt, quyết định tại T+3h KHÔNG được thấy các nến đó.
    assert opens(store, as_of=T + 3 * H)[-1] == T - H
    assert opens(store, as_of=src.now)[-1] == T + 5 * H


def test_gap_repaired_when_exchange_has_it(store):  # 1-C06
    src = FakeBinance()
    hole = {T - 9 * H, T - 8 * H}
    src.absent = set(hole)
    r = sync(src, store)
    assert r.missing == ((T - 9 * H, T - 8 * H),) and not r.complete
    r = sync(src, store)  # sàn vẫn không có → vẫn báo thiếu, không bịa nến
    assert r.missing == ((T - 9 * H, T - 8 * H),) and hole.isdisjoint(opens(store))
    src.absent = set()
    r = sync(src, store)
    assert r.accepted == 2 and r.complete
    fixed = [c for c in store.read(S, as_of=T + H, limit=50) if c.open_time in hole]
    assert all(c.available_at == src.now and CandleFlag.BACKFILL not in c.flags for c in fixed)


def test_missing_tail_reported(store):
    src = FakeBinance()
    sync(src, store)
    src.now += 2 * H
    src.absent = {T + H}
    r = sync(src, store)
    assert r.last_open == T and r.missing == ((T + H, T + H),)


def test_exchange_revision_point_in_time(store):  # 1-C03
    src = FakeBinance()
    sync(src, store)
    src.override[T - H] = row(T - H, close="100.9")
    src.now += timedelta(minutes=20)
    assert sync(src, store).revised == 1
    before = store.read(S, as_of=src.now - timedelta(minutes=1), limit=1)[0]
    after = store.read(S, as_of=src.now, limit=1)[0]
    assert (before.close, before.revision) == (Decimal("100.5"), 0)
    assert (after.close, after.revision) == (Decimal("100.9"), 1)
    assert len(opens(store)) == 20  # mỗi giờ chỉ một nến


# --- nến vừa đóng: sàn chưa chốt số -------------------------------------------------------------

SEC = timedelta(seconds=1)


def ask(src, store, seen, sec, close):
    """Hỏi lúc ``sec`` giây sau khi nến ``T`` đóng; sàn đang trả giá đóng ``close``."""
    src.now = T + timedelta(hours=1) + sec * SEC
    src.override[T] = row(T, close=close)
    return sync_series(src, store, S, history=20 * H, clock=lambda: src.now, seen=seen)


@pytest.fixture
def loaded(store):
    src = FakeBinance()
    sync(src, store)
    return src


def newest(store):
    c = store.read(S, as_of=T + 99 * H, limit=1)[0]
    return c.open_time, str(c.close), c.revision


def test_just_closed_candle_is_not_even_considered_before_settle(loaded, store):
    seen = {}
    for _ in range(2):
        r = ask(loaded, store, seen, 14.999, "100.4")
        assert r.last_open == T - H and r.complete and not seen
    assert loaded.calls[-1][1] == T - H  # không xin nến đó


def test_needs_two_identical_reads_in_a_row(loaded, store):
    # Như đo thật: máy chủ sàn trả xen kẽ số đúng (100.6) và số thiếu.
    seen = {}
    for sec, close in ((15, "100.4"), (20, "100.6"), (25, "100.5"), (30, "100.6")):
        r = ask(loaded, store, seen, sec, close)
        assert (r.last_open, r.complete, r.accepted, S in seen) == (T - H, True, 0, True)
    r = ask(loaded, store, seen, 35, "100.6")
    assert r.accepted == 1 and r.last_open == T and not seen
    assert newest(store) == (T, "100.6", 0)
    (c,) = store.read(S, as_of=T + 99 * H, limit=1)
    assert c.available_at == loaded.now  # biết từ lần hỏi thứ hai, không phải lần đầu


def test_after_trust_one_read_is_enough(loaded, store):
    seen = {}
    assert ask(loaded, store, seen, 59.999, "100.4").accepted == 0
    assert ask(loaded, store, seen, 60, "100.6").accepted == 1 and not seen
    assert newest(store) == (T, "100.6", 0)


def test_volume_only_difference_is_still_not_settled(loaded, store):
    seen = {}
    ask(loaded, store, seen, 15, "100.6")
    loaded.now += 5 * SEC
    loaded.override[T] = row(T, close="100.6", _8=99)
    assert sync(loaded, store).accepted == 0
    assert sync_series(loaded, store, S, history=20 * H, clock=lambda: loaded.now,
                       seen=seen).accepted == 0


def test_previous_candle_never_confirms_the_next(loaded, store):
    seen = {}
    ask(loaded, store, seen, 15, "100.6")
    loaded.now += H
    r = sync_series(loaded, store, S, history=20 * H, clock=lambda: loaded.now, seen=seen)
    assert r.last_open == T and seen[S][0] == to_epoch_ms(T + H)


def test_first_load_leaves_the_unsettled_candle_for_later(store):
    src, seen = FakeBinance(now=T + 20 * SEC), {}
    r = sync_series(src, store, S, history=20 * H, clock=lambda: src.now, seen=seen)
    assert r.last_open == T - 2 * H and r.complete
    src.now += 5 * SEC
    r = sync_series(src, store, S, history=20 * H, clock=lambda: src.now, seen=seen)
    assert r.last_open == T - H
    (c,) = store.read(S, as_of=T + H, limit=1)
    assert CandleFlag.BACKFILL not in c.flags and c.available_at == src.now


def test_restart_right_after_accepting_changes_nothing(loaded, store):
    seen = {}
    ask(loaded, store, seen, 15, "100.6")
    ask(loaded, store, seen, 20, "100.6")
    r = ask(loaded, store, {}, 25, "100.4")  # khởi động lại, gặp máy chủ còn số thiếu
    assert (r.revised, r.last_open, r.complete) == (0, T, True)
    assert newest(store) == (T, "100.6", 0)


def test_exchange_has_no_candle_yet_is_reported_missing(loaded, store):
    loaded.absent = {T}
    r = ask(loaded, store, seen := {}, 30, "100.6")
    assert r.missing == ((T, T),) and not seen


def test_empty_answer_while_waiting_is_missing_not_a_crash(loaded, store, monkeypatch):
    monkeypatch.setattr(loaded, "klines", lambda *a, **k: [])
    r = ask(loaded, store, {}, 30, "100.6")
    assert (r.accepted, r.last_open, r.missing) == (0, T - H, ((T, T),))


def test_quarantine_stored_once_and_reported_missing(store):
    src = FakeBinance()
    src.override[T - 5 * H] = row(T - 5 * H, _2="1", _11="\x00")
    r = sync(src, store)
    assert r.quarantined == 1 and r.missing == ((T - 5 * H, T - 5 * H),)
    sync(src, store)
    assert store.quarantine_counts(S) == {"INVALID_OHLC": 1}


def test_nan_row_does_not_break_batch(store):
    p = store.ingest(S, [row(T - H), row(T - 2 * H, _1=float("nan"))], server_time=T,
                     ingested_at=T, backfill=False)
    assert p.accepted == 1 and store.quarantine_counts(S) == {"BAD_NUMBER": 1}


def test_no_server_time_no_ingest(store):  # 1-C11
    src = FakeBinance()
    src.now = None
    with pytest.raises(SyncError, match="SERVER_TIME_UNKNOWN"):
        sync_series(src, store, S, history=5 * H, clock=lambda: T)
    assert src.calls == [] and store.bounds(S) is None


def test_no_progress_page_stops(store, monkeypatch):
    monkeypatch.setattr(candle_sync, "PAGE", 2)

    class Stuck(FakeBinance):
        def klines(self, *a, **k):
            assert len(self.calls) < 10, "lặp vô hạn"
            self.calls.append(None)
            return [row(T - 20 * H), row(T - 19 * H)]
    with pytest.raises(SyncError, match="NO_PROGRESS"):
        sync(Stuck(), store)
    assert store.bounds(S) is None


def test_env_symbol_timeframe_never_mixed(store):  # 1-C12
    sync(FakeBinance(), store)
    others = [Series(BinanceEnv.TESTNET, "BTCUSDT", Timeframe.H1),
              Series(BinanceEnv.MAINNET, "ETHUSDT", Timeframe.H1),
              Series(BinanceEnv.MAINNET, "BTCUSDT", Timeframe.H4)]
    assert all(store.bounds(s) is None and opens(store, s) == [] for s in others)
    src = FakeBinance()
    src.override[T - H] = row(T - H, close="99.5")
    assert sync(src, store, others[0]).accepted == 20  # không thành revision của MAINNET
    assert store.read(S, as_of=T + H, limit=1)[0].close == Decimal("100.5")


def test_concurrent_ingest_no_duplicates(store):  # 1-C13
    rows, plans, errors = [row(T - k * H) for k in range(1, 30)], [], []
    gate = threading.Barrier(6)

    def work():
        gate.wait()
        try:
            plans.append(store.ingest(S, rows, server_time=T, ingested_at=T, backfill=False))
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and sum(p.accepted for p in plans) == 29 and len(opens(store)) == 29


def test_db_rejects_bad_candle_even_with_raw_sql(pg_repo, store):
    store.ingest(S, [row(T - H)], server_time=T, ingested_at=T, backfill=False)
    for change in ("high = 1", "low = 0", "env = 'X'", "timeframe = '5m'"):
        col, val = change.split(" = ")
        cols = [c for c in ("env,symbol,timeframe,open_time,revision,open,high,low,close,volume,"
                            "quote_volume,trades,taker_buy_volume,taker_buy_quote_volume,"
                            "ingested_at,available_at,flags").split(",")]
        sel = [val if c == col else "9" if c == "revision" else c for c in cols]
        with pytest.raises(Exception, match="ck_candles"), pg_repo.engine.begin() as conn:
            conn.execute(text(f"INSERT INTO candles ({','.join(cols)}) "
                              f"SELECT {','.join(sel)} FROM candles"))


# --- CLI + gateway thật (mạng giả lập) -----------------------------------------------------------


def run_cli(monkeypatch, url, handler, *args):
    from binance_gateway import client as mod
    real = httpx.Client
    monkeypatch.setattr(mod.httpx, "Client",
                        lambda **k: real(**k | {"transport": httpx.MockTransport(handler)}))
    return cli.main(["sync", *args], env={"CT_DATABASE_URL": url})


def test_cli_418_halts_and_stops(pg_url, pg_repo, monkeypatch, capsys):  # 1-C10
    from crypto_trading.safety.supervisor import SafetySupervisor
    calls = []

    def h(req):
        calls.append(req.url.path)
        return httpx.Response(418, json={"code": -1003})
    assert run_cli(monkeypatch, pg_url, h, "--env", "MAINNET") == 1
    assert calls == ["/fapi/v1/time"]  # sau 418 không gửi thêm request nào
    safety = SafetySupervisor(pg_repo, "safety-1")
    assert safety.state is SafetyState.HALTED and safety.last().reason_code == "IP_BANNED"


@pytest.mark.parametrize("resp", [httpx.Response(429), httpx.Response(200, text="<html>"),
                                  httpx.Response(200, json={"code": 1})])
def test_cli_bad_klines_writes_nothing(pg_url, store, monkeypatch, resp):  # 1-C10
    def h(req):
        if req.url.path == "/fapi/v1/time":
            now = datetime.now(UTC)
            return httpx.Response(200, json={"serverTime": int(now.timestamp() * 1000)})
        return resp
    assert run_cli(monkeypatch, pg_url, h, "--env", "TESTNET", "--days", "1") == 1
    assert store.bounds(Series(BinanceEnv.TESTNET, "BTCUSDT", Timeframe.H1)) is None


def test_cli_requires_env_and_db(capsys):
    with pytest.raises(SystemExit):
        cli.main(["sync"], env={})
    assert cli.main(["sync", "--env", "MAINNET"], env={}) == 2
    assert cli.main(["sync", "--env", "MAINNET", "--days", "0"], env={}) == 2
