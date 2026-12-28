"""``ct-market verify``: so mọi nến đã lưu với sàn (Gate GĐ1, điều kiện 2)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, insert, select, text

from crypto_trading.common.enums import BinanceEnv, SafetyState, Timeframe
from crypto_trading.common.time import floor_epoch_ms, from_epoch_ms
from crypto_trading.contracts.candle import DELTAS
from crypto_trading.ingestion import candle_verify, cli
from crypto_trading.ingestion.candle_feed import SYMBOLS
from crypto_trading.ingestion.candle_sync import SyncError
from crypto_trading.ingestion.candle_verify import (
    arrival_lines,
    arrivals,
    compare,
    report_lines,
    verify_series,
)
from crypto_trading.ingestion.candles import Series, plan_ingest
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.schema import candle_quarantine, candles
from tests.test_candles import REAL, FakeBinance, H, S, T, row

LAST = T - H


def stored(rows, *, at=T, backfill=False, s=S, server=T + timedelta(days=1)):
    plan = plan_ingest(rows, {}, series=s, server_time=server, ingested_at=at, backfill=backfill)
    assert not plan.quarantine
    return plan.candles


def hours(n, last=LAST):
    return [last - i * H for i in reversed(range(n))]


# --- so sánh (hàm thuần) -------------------------------------------------------------------------


def test_all_equal():
    rows = [row(t) for t in hours(30)]
    r = compare(S, stored(rows), rows, last=LAST)
    assert r.ok and r.matched == r.expected == 30 and r.first == LAST - 29 * H
    assert report_lines(r) == [
        "[KHỚP ] BTCUSDT H1: khớp 30 / 30 nến, mở từ 06:00 21/12/2026 tới 11:00 22/12/2026"]


def test_trailing_zeros_are_the_same_number():
    r = compare(S, stored([row(LAST, close="100.50")]), [row(LAST, close="100.5000")], last=LAST)
    assert r.ok


@pytest.mark.parametrize("i,value,name", [
    (1, "100.1", "open"), (2, "101.1", "high"), (3, "98.9", "low"), (4, "100.4", "close"),
    (5, "10.001", "volume"), (7, "1000.1", "quote_volume"), (8, 6, "trades"),
    (9, "4.1", "taker_buy_volume"), (10, "400.1", "taker_buy_quote_volume")])
def test_every_column_is_compared(i, value, name):
    rows = [row(t) for t in hours(3)]
    theirs = [rows[0], row(LAST - H, **{f"_{i}": value}), rows[2]]
    r = compare(S, stored(rows), theirs, last=LAST)
    assert not r.ok and r.matched == 2
    ((t, off),) = r.different
    assert t == LAST - H and [(k, str(b)) for k, _, b in off] == [(name, str(value))]


def test_columns_match_a_real_row():
    """Số chép tay từ dòng thật của sàn, không qua phần nạp nến."""
    t, v = candle_verify._exchange_values(REAL)
    assert t == datetime(2026, 12, 22, 1, tzinfo=UTC)
    assert {k: str(x) for k, x in v.items()} == {
        "open": "45005.50", "high": "45150.00", "low": "44786.00", "close": "45064.60",
        "volume": "7945.307", "quote_volume": "356950160.92830", "trades": "192816",
        "taker_buy_volume": "4272.447", "taker_buy_quote_volume": "191965888.39110"}


def test_missing_in_store_middle_and_tail():
    rows = [row(t) for t in hours(6)]
    r = compare(S, stored(rows[:2] + rows[3:5]), rows, last=LAST)
    assert not r.ok and r.missing == (LAST - 3 * H, LAST) and r.matched == 4 and r.expected == 6


def test_exchange_does_not_return_a_stored_candle():
    rows = [row(t) for t in hours(4)]
    r = compare(S, stored(rows), [rows[0], rows[2], rows[3]], last=LAST)
    assert not r.ok and r.extra == (LAST - 2 * H,) and r.matched == 3


def test_absent_on_both_sides_is_still_not_ok():
    rows = [row(t) for t in hours(4)]
    rows.pop(1)
    r = compare(S, stored(rows), rows, last=LAST)
    assert not r.ok and r.absent == (LAST - 2 * H,) and not r.missing and not r.extra


def test_exchange_returns_nothing():
    rows = [row(t) for t in hours(3)]
    r = compare(S, stored(rows), [], last=LAST)
    assert not r.ok and r.matched == 0 and len(r.extra) == 3


def test_empty_store_is_never_ok():
    r = compare(S, [], [row(LAST)], last=LAST)
    assert not r.ok and r.expected == 0
    assert report_lines(r) == ["[THIẾU] BTCUSDT H1: kho chưa có nến nào"]


@pytest.mark.parametrize("bad", [None, {}, [], "x", row(LAST)[:9], row(LAST, _4="abc"),
                                 row(LAST, _4="NaN"), row(LAST, _0="1"),
                                 row(LAST + timedelta(minutes=1))])
def test_unreadable_exchange_row_is_never_ok(bad):
    rows = [row(t) for t in hours(3)]
    r = compare(S, stored(rows), [*rows, bad], last=LAST)
    assert not r.ok and r.unreadable == 1 and r.matched == 3
    assert "Sàn trả 1 dòng không đọc được" in report_lines(r)[-1]


@pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity"])
def test_not_a_number_is_unreadable_not_different(value):
    rows = [row(t) for t in hours(3)]
    r = compare(S, stored(rows), [*rows[:2], row(LAST, close=value)], last=LAST)
    assert not r.ok and r.unreadable == 1 and r.extra == (LAST,) and not r.different


def test_exchange_repeats_a_candle():
    rows, other = [row(t) for t in hours(3)], row(LAST, close="99.5")
    assert compare(S, stored(rows), [*rows, rows[-1]], last=LAST).ok
    for answer in ([*rows, other], [*rows[:2], other, rows[2]]):  # bản đúng tới trước hoặc sau
        r = compare(S, stored(rows), answer, last=LAST)
        assert not r.ok and r.unreadable == 1


def test_newer_candles_are_ignored():
    rows = [row(t) for t in hours(3)]
    newer = row(T, close="99.5")
    r = compare(S, stored([*rows, row(T)]), [*rows, newer], last=LAST)
    assert r.ok and r.expected == 3
    assert compare(S, stored([row(T)]), [newer], last=LAST).first is None


@pytest.mark.parametrize("tf", list(Timeframe))
def test_step_follows_timeframe(tf):
    s, d = Series(BinanceEnv.MAINNET, "ETHUSDT", tf), DELTAS[tf]
    last = datetime(2026, 12, 21, tzinfo=UTC)
    rows = [row(last - i * d, tf=tf) for i in reversed(range(5))]
    assert compare(s, stored(rows, s=s), rows, last=last).ok
    r = compare(s, stored(rows[:1] + rows[2:], s=s), rows, last=last)
    assert r.expected == 5 and r.missing == (last - 3 * d,)


def test_long_lists_are_cut_but_counted():
    rows = [row(t) for t in hours(1200)]
    r = compare(S, stored(rows[:1]), rows, last=LAST)
    line = report_lines(r)[1]
    assert "Sàn có, kho thiếu 1.199:" in line and line.endswith("; và 1.189 nến nữa")
    assert line.count("/2026") == candle_verify.SHOWN


def test_difference_shows_both_numbers():
    rows = [row(t) for t in hours(2)]
    r = compare(S, stored(rows), [rows[0], row(LAST, close="100.7", _8=9)], last=LAST)
    assert report_lines(r)[1].strip() == (
        "Khác số 1: 11:00 22/12/2026 (close: kho 100.5, sàn 100.7, trades: kho 5, sàn 9)")


# --- nến tới nhanh hay chậm ----------------------------------------------------------------------


def test_arrival_delays():
    times = hours(121)
    on_time = [c for t in times[:-1] for c in stored([row(t)], at=t + H + timedelta(seconds=21))]
    late = stored([row(LAST)], at=T + timedelta(hours=2, minutes=5))
    newer = stored([row(T)], at=T + 9 * H)
    a = arrivals(on_time + late + newer, last=LAST, step=H)
    assert a.have == a.expected == 120  # nến thứ 121 nằm ngoài 5 ngày; nến mới hơn chưa xét
    assert arrival_lines("BTCUSDT H1", a) == [
        "BTCUSDT H1: có 120 / 120 nến, chậm nhất 2 giờ 5 phút sau khi đóng "
        "(nến mở 11:00 22/12/2026)",
        "        Trễ quá 2 phút, 1 nến: 11:00 22/12/2026 trễ 2 giờ 5 phút"]


def test_arrival_exactly_at_grace_is_not_late():
    a = arrivals(stored([row(LAST)], at=T + timedelta(minutes=2)), last=LAST, step=H)
    assert arrival_lines("X", a) == [
        "X: có 1 / 120 nến, chậm nhất 2 phút sau khi đóng (nến mở 11:00 22/12/2026)"]


def test_arrival_does_not_invent_delay_for_backfill_and_revision():
    first = stored([row(t) for t in hours(3)], backfill=True)
    fixed = plan_ingest([row(LAST, close="99.5")], {LAST: first[-1]}, series=S, server_time=T,
                        ingested_at=T + 9 * H, backfill=False).candles
    a = arrivals(first[:2] + fixed, last=LAST, step=H)
    assert a.delays == () and (a.have, a.backfilled, a.revised) == (3, 2, 1)
    assert arrival_lines("X", a) == [
        "X: có 3 / 120 nến", "        2 nến nạp sẵn lúc cài, không biết trễ hay không",
        "        1 nến sàn sửa số sau khi app đã nhận"]


# --- sàn giả + TimescaleDB thật ------------------------------------------------------------------


@pytest.fixture
def store(pg_repo):
    return CandleStore(pg_repo)


def fill(store, rows, s=S, at=T, server=T + timedelta(days=1)):
    store.ingest(s, rows, server_time=server, ingested_at=at, backfill=False)


def test_reads_every_page_from_first_candle(store, monkeypatch):
    monkeypatch.setattr("crypto_trading.ingestion.candle_sync.PAGE", 7)
    src = FakeBinance(now=T + timedelta(minutes=10))
    fill(store, [row(t) for t in hours(40)])
    r, a = verify_series(src, store, S)
    assert r.ok and r.expected == 40 and len(src.calls) == 6
    assert src.calls[0] == (LAST - 39 * H, LAST) and a.have == 40


def test_old_error_far_from_the_tail_is_found(store):
    """Chỗ ``ct-market sync`` không thấy: nến cũ hơn ``RECHECK`` nến cuối."""
    src = FakeBinance(now=T + timedelta(minutes=10))
    old = LAST - 35 * H
    fill(store, [row(t, close="99.5" if t == old else "100.5") for t in hours(40)])
    r, _ = verify_series(src, store, S)
    assert not r.ok and [t for t, _ in r.different] == [old] and r.matched == 39


@pytest.mark.parametrize("minutes,last", [(4, LAST - H), (5, LAST), (59, LAST)])
def test_just_closed_candle_waits_five_minutes(store, minutes, last):
    src = FakeBinance(now=T + timedelta(minutes=minutes))
    fill(store, [row(t) for t in hours(5, last=last)])
    r, _ = verify_series(src, store, S)
    assert r.ok and r.last == last


def test_missing_newest_candle_is_reported(store):
    src = FakeBinance(now=T + timedelta(minutes=5))
    fill(store, [row(t) for t in hours(5, last=LAST - H)])
    assert verify_series(src, store, S)[0].missing == (LAST,)


def test_latest_revision_is_compared(store):
    src = FakeBinance(now=T + timedelta(minutes=10))
    src.override[LAST] = row(LAST, close="99.5")
    fill(store, [row(t) for t in hours(5)])
    assert not verify_series(src, store, S)[0].ok
    fill(store, [row(LAST, close="99.5")], at=T + timedelta(days=300))  # đồng hồ máy chạy nhanh
    r, a = verify_series(src, store, S)
    assert r.ok and a.revised == 1


def test_no_server_time_means_no_report(store):
    fill(store, [row(LAST)])
    src = FakeBinance(now=None)
    with pytest.raises(SyncError, match="SERVER_TIME_UNKNOWN"):
        verify_series(src, store, S)
    assert src.calls == []


def test_empty_store_asks_no_candles(store):
    src = FakeBinance()
    r, a = verify_series(src, store, S)
    assert not r.ok and r.first is None and a.have == 0 and src.calls == []


# --- lệnh trên màn hình --------------------------------------------------------------------------


def exchange(change=lambda t, r: r):
    """Sàn giả trả lời HTTP, giờ thật của máy."""
    def h(req):
        if req.url.path == "/fapi/v1/time":
            return httpx.Response(200, json={"serverTime": floor_epoch_ms(datetime.now(UTC))})
        assert req.method == "GET" and req.url.path == "/fapi/v1/klines"
        assert "X-MBX-APIKEY" not in req.headers
        q = req.url.params
        tf = Timeframe(q["interval"])
        d, out = DELTAS[tf], []
        t, end = from_epoch_ms(int(q["startTime"])), from_epoch_ms(int(q["endTime"]))
        while t <= end and len(out) < int(q["limit"]):
            r = change(t, row(t, tf=tf))
            out += [] if r is None else [r]
            t += d
        return httpx.Response(200, json=out)
    return h


def run(monkeypatch, url, handler, *args):
    from binance_gateway import client as mod
    real = httpx.Client
    monkeypatch.setattr(mod.httpx, "Client",
                        lambda **k: real(**k | {"transport": httpx.MockTransport(handler)}))
    return cli.main(["verify", *(args or ("--env", "MAINNET"))], env={"CT_DATABASE_URL": url})


def closed_times(tf, count):
    d, epoch = DELTAS[tf], datetime.fromtimestamp(0, UTC)
    newest = epoch + ((datetime.now(UTC) - epoch) // d - 1) * d
    return [newest - i * d for i in reversed(range(count))]


@pytest.fixture
def full(store, pg_repo):
    """Kho đủ sáu ngày cho cả hai cặp, ba khung, tới nến vừa đóng; mỗi nến tới sau 20 giây."""
    values = []
    for symbol in SYMBOLS:
        for tf in Timeframe:
            d, s = DELTAS[tf], Series(BinanceEnv.MAINNET, symbol, tf)
            for t in closed_times(tf, timedelta(days=6) // d + 1):
                (c,) = stored([row(t, tf=tf)], at=t + d + timedelta(seconds=20), s=s,
                              server=t + d)
                values.append(c.model_dump() | {"env": "MAINNET", "timeframe": tf.value,
                                                "flags": []})
    with pg_repo.engine.begin() as conn:
        conn.execute(insert(candles), values)
    return store


def counts(repo):
    with repo.engine.connect() as conn:
        return [conn.execute(select(func.count()).select_from(t)).scalar_one()
                for t in (candles, candle_quarantine)] + [
            conn.execute(text("SELECT count(*) FROM safety_transitions")).scalar_one()]


def test_cli_all_good(full, pg_url, pg_repo, monkeypatch, capsys):
    before = counts(pg_repo)
    assert run(monkeypatch, pg_url, exchange()) == 0
    out = capsys.readouterr().out
    assert out.count("[KHỚP ]") == 6 and out.count("có 120 / 120 nến, chậm nhất 20 giây") == 2
    assert out.rstrip().endswith("KẾT QUẢ: ĐẠT, mọi nến khớp 100 %")
    assert counts(pg_repo) == before


def test_cli_one_wrong_number_fails_and_changes_nothing(full, pg_url, pg_repo, monkeypatch,
                                                        capsys):
    before = counts(pg_repo)
    day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    bad = day - timedelta(days=3)
    h = exchange(lambda t, r: r[:4] + ["100.6"] + r[5:] if t == bad else r)
    assert run(monkeypatch, pg_url, h) == 1
    out = capsys.readouterr().out
    assert "close: kho 100.5, sàn 100.6" in out and "KẾT QUẢ: KHÔNG ĐẠT" in out
    assert counts(pg_repo) == before  # không tự sửa


def test_cli_short_history_fails(store, pg_url, monkeypatch, capsys):
    """Khớp hết nhưng chưa đủ 5 ngày H1 thì chưa phải ĐẠT."""
    for symbol in SYMBOLS:
        for tf in Timeframe:
            fill(store, [row(t, tf=tf) for t in closed_times(tf, 3)],
                 s=Series(BinanceEnv.MAINNET, symbol, tf), at=datetime.now(UTC),
                 server=datetime.now(UTC))
    assert run(monkeypatch, pg_url, exchange()) == 1
    out = capsys.readouterr().out
    assert out.count("[KHỚP ]") == 6 and "KẾT QUẢ: KHÔNG ĐẠT" in out


@pytest.mark.parametrize("resp", [httpx.Response(503), httpx.Response(200, text="<html>")])
def test_cli_network_trouble_is_not_a_mismatch(full, pg_url, monkeypatch, capsys, resp):
    ok = exchange()

    def h(req):
        return resp if req.url.params.get("symbol") == "ETHUSDT" else ok(req)
    assert run(monkeypatch, pg_url, h) == 1
    out = capsys.readouterr().out
    assert out.count("[KHỚP ]") == 3 and out.count("[LỖI  ] ETHUSDT") == 3
    assert "CHƯA KIỂM XONG" in out and "KHÔNG ĐẠT" not in out and "KẾT QUẢ: ĐẠT" not in out


def test_cli_418_halts_and_stops(full, pg_url, pg_repo, monkeypatch, capsys):
    from crypto_trading.safety.supervisor import SafetySupervisor
    calls = []

    def h(req):
        calls.append(req.url.path)
        return httpx.Response(418, json={"code": -1003})
    assert run(monkeypatch, pg_url, h) == 1
    assert calls == ["/fapi/v1/time"]
    out = capsys.readouterr().out
    assert "ĐỪNG chạy lại" in out and "KẾT QUẢ" not in out
    assert SafetySupervisor(pg_repo, "safety-1").state is SafetyState.HALTED


def test_cli_database_error_names_only_the_type(pg_url, pg_repo, monkeypatch, capsys):
    with pg_repo.engine.begin() as conn:
        conn.execute(text("ALTER TABLE candles RENAME TO candles_x"))
    assert run(monkeypatch, pg_url, exchange()) == 1
    out = capsys.readouterr().out
    assert "ProgrammingError" in out and "SELECT" not in out and "CHƯA KIỂM XONG" in out


def test_cli_needs_env_and_database(capsys):
    with pytest.raises(SystemExit):
        cli.main(["verify"], env={})
    assert cli.main(["verify", "--env", "MAINNET"], env={}) == 2
    assert "Thiếu CT_DATABASE_URL" in capsys.readouterr().err


def test_file_runs_on_its_own():
    """Chép riêng file này vào bản đang cài (chưa có lệnh ``verify``) vẫn chạy được."""
    tree = ast.parse(Path(candle_verify.__file__).read_text(encoding="utf-8"))
    names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "crypto_trading.ingestion.cli" not in names
    assert not any(n.level for n in ast.walk(tree) if isinstance(n, ast.ImportFrom))
    assert isinstance(tree.body[-1], ast.If)  # if __name__ == "__main__"
