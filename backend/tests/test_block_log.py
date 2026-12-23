"""FAST-07 (case 2-C10 … 2-C12): nhật ký các lần chặn mở lệnh mới."""

from __future__ import annotations

import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, EconomicEvent
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.safety import block_recorder
from crypto_trading.safety.block_recorder import BlockRecorder
from crypto_trading.safety.entry_gate import BlockReason, EntryBlock
from crypto_trading.storage.block_log import BlockLogStore, BlockSpan, LogRow, spans
from tests.conftest import T0
from tests.test_auth import HASH, PASSWORD, URL

R, SEC = BlockReason, timedelta(seconds=1)
CPI = EntryBlock(R.CALENDAR_HIGH, event=EconomicEvent.CPI, until=T0 + 900 * SEC)
BTC, ETH = (EntryBlock(R.PRICE_STALE, s) for s in ("BTCUSDT", "ETHUSDT"))


class Gate:
    def __init__(self):
        self.now, self.list = T0, []

    def blocks(self):
        return self.list


@pytest.fixture
def rig(pg_repo):
    g = Gate()
    store = BlockLogStore(pg_repo)
    return g, store, BlockRecorder(g, store, clock=lambda: g.now)


def step(rig, *blocks, after=1):
    g, _, rec = rig
    g.now, g.list = g.now + after * SEC, list(blocks)
    return rec.run_once()


def history(rig):
    g, store, _ = rig
    return spans(store.rows(as_of=g.now))


def test_only_changes_are_written(rig):
    assert step(rig) == 1  # START
    assert step(rig) == 0
    assert step(rig, CPI, BTC) == 2  # giây 3
    assert step(rig, BTC, CPI) == 0
    assert step(rig, CPI, ETH) == 2  # giây 5: BTC hết, ETH bắt đầu
    assert step(rig) == 2  # giây 6
    at = [T0 + n * SEC for n in range(9)]
    assert history(rig) == [
        BlockSpan("PRICE_STALE", "ETHUSDT", None, None, at[5], at[6]),
        BlockSpan("PRICE_STALE", "BTCUSDT", None, None, at[3], at[5]),
        BlockSpan("CALENDAR_HIGH", None, "CPI", CPI.until, at[3], at[6])]


def test_same_reason_again_is_a_new_span(rig):
    for b in ([BTC], [], [BTC]):
        step(rig, *b)
    first, second = history(rig)[1], history(rig)[0]
    assert first.ended_at == T0 + 2 * SEC and second.started_at == T0 + 3 * SEC
    assert second.ended_at is None and not second.interrupted


def test_old_rows_of_a_dropped_rule_still_read(rig):
    """DEC-53: nhật ký chỉ-thêm còn dòng của luật đã bỏ; đọc ra nguyên văn, không lỗi."""
    g, store, _ = rig
    store.write([LogRow("eb_cu1", T0, "BLOCKED", "VOLATILITY", "BTCUSDT"),
                 LogRow("eb_cu2", T0 + SEC, "CLEARED", "VOLATILITY", "BTCUSDT")])
    g.now = T0 + 5 * SEC
    assert history(rig) == [BlockSpan("VOLATILITY", "BTCUSDT", None, None, T0, T0 + SEC)]


def test_restart_never_invents_an_end_time(rig):
    g, store, _ = rig
    step(rig, BTC)
    g.now += 3600 * SEC
    again = BlockRecorder(g, store, clock=lambda: g.now)
    assert again.run_once() == 2  # START + BTC vẫn chặn
    new, old = history(rig)
    assert (old.started_at, old.ended_at, old.interrupted) == (T0 + SEC, None, True)
    assert (new.started_at, new.ended_at, new.interrupted) == (g.now, None, False)


def test_db_error_keeps_true_times(rig, monkeypatch):
    g, store, rec = rig
    real, fail = BlockLogStore.write, [True]

    def write(self, rows):
        if fail[0]:
            raise RuntimeError("postgresql://SECRET")
        real(self, rows)
    monkeypatch.setattr(BlockLogStore, "write", write)
    assert step(rig, BTC) == 0 and step(rig) == 0
    fail[0] = False
    assert step(rig) == 3 and step(rig) == 0
    [s] = history(rig)
    assert (s.started_at, s.ended_at) == (T0 + SEC, T0 + 2 * SEC)


def test_unsure_commit_is_not_duplicated(rig, monkeypatch):
    # Ghi xong nhưng mất kết nối trước khi biết → lần sau ghi lại, không nhân đôi.
    real, first = BlockLogStore.write, [True]

    def write(self, rows):
        real(self, rows)
        if first.pop() if first else False:
            raise ConnectionError
    monkeypatch.setattr(BlockLogStore, "write", write)
    assert step(rig, BTC) == 0
    step(rig, BTC)
    assert len(rig[1].rows(as_of=rig[0].now)) == 2 and len(history(rig)) == 1


def test_pending_is_bounded(rig, monkeypatch):
    monkeypatch.setattr(block_recorder, "MAX_PENDING", 3)
    monkeypatch.setattr(BlockLogStore, "write", lambda *a: 1 / 0)
    for b in ([BTC], [], [ETH], []):
        step(rig, *b)
    assert [r.kind for r in rig[2]._pending] == ["CLEARED", "BLOCKED", "CLEARED"]


def test_rows_point_in_time_and_newest_first_cut(rig):
    g, store, _ = rig
    for b in ([BTC], [], [ETH]):
        step(rig, *b)
    assert [r.kind for r in store.rows(as_of=T0 + SEC)] == ["START", "BLOCKED"]
    cut = store.rows(as_of=g.now, limit=2)
    assert [(r.kind, r.symbol) for r in cut] == [("CLEARED", "BTCUSDT"), ("BLOCKED", "ETHUSDT")]
    assert [s.symbol for s in spans(cut)] == ["ETHUSDT"]  # mất đầu → bỏ, không đoán


@pytest.mark.parametrize("row", [LogRow("a", T0, "START", "X"), LogRow("a", T0, "BLOCKED"),
                                 LogRow("a", T0, "LẠ", "X")])
def test_db_rejects_bad_rows(pg_repo, row):
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError):
        BlockLogStore(pg_repo).write([row])


def test_running_app_records_and_api_reads(pg_repo):
    cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    app = create_app(pg_repo, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=())
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get("/api/blocks/history").status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        for _ in range(100):
            if got := c.get("/api/blocks/history?limit=200").json()["spans"]:
                break
            time.sleep(0.05)
        assert {"MAINTENANCE_UNKNOWN", "PRICE_STALE"} <= {s["reason"] for s in got}
        assert all(s["ended_at"] is None and not s["interrupted"] for s in got)
        assert len(c.get("/api/blocks/history?limit=2").json()["spans"]) == 2
    import threading
    assert not any(t.name == "ct-block-log" for t in threading.enumerate())
