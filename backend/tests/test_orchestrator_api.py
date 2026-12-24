"""DSH-03 (case 2-C36, 2-C37): trạng thái bộ điều phối."""

from __future__ import annotations

import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.api.orchestrator import router
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.orchestrator.jobs import JobRow, JobRunner, JobState
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage.event_log import EventLogStore
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_jobs import MIN, SEC, H, Rig


class ApiRig(Rig):
    def build(self, *handlers):
        self.jr = JobRunner(self.jobs, self.events, handlers, clock=lambda: self.now)
        self.scanner = EventScanner(self.events, self.jr, clock=lambda: self.now)
        app = FastAPI()
        app.include_router(router(self.scanner, self.jr, self.events, self.jobs,
                                  lambda: self.now))
        self.client = TestClient(app)
        return self

    def get(self):
        r = self.client.get("/api/orchestrator")
        assert r.status_code == 200
        return r.json()


@pytest.fixture
def x(pg_repo):
    return ApiRig(pg_repo)


def test_nothing_yet_is_unknown_not_healthy(x):
    d = x.build().get()
    assert (d["scan_status"], d["scanned_at"], d["handlers"], d["waiting"]) == (
        "MISSING", None, [], 0)
    assert d["events"] == d["events_24h"] == d["jobs"] == d["dead"] == []


def test_scan_goes_stale_and_shows_the_error_code_only(x, monkeypatch):
    x.build()
    x.scanner.run_once()
    x.now += 5 * MIN
    assert x.get()["scan_status"] == "HEALTHY"

    def boom(*_):
        raise RuntimeError("postgresql://SECRET")
    monkeypatch.setattr(EventLogStore, "scan", boom)
    x.now += SEC
    x.scanner.run_once()
    d = x.get()
    assert (d["scan_status"], d["scan_error"]) == ("STALE", "RuntimeError")
    assert d["scanned_at"] == "2026-12-22T05:00:00Z" and "SECRET" not in str(d)


def test_events_newest_first_and_counted_for_one_day(x):
    x.build()
    x.news("cu")
    x.now += 24 * H
    x.news(*(f"n{i:02}" for i in range(22)))
    d = x.get()
    assert [e["subject"][-3:] for e in d["events"]] == [f"n{i:02}" for i in range(21, 1, -1)]
    assert d["events_24h"] == [{"event_type": "NEWS_PUBLISHED", "count": 22}]
    x.now -= SEC  # chưa tới lúc biết
    d = x.get()
    assert [e["subject"] for e in d["events"]] == ["FED_NEWS:cu"]
    assert d["events_24h"] == [{"event_type": "NEWS_PUBLISHED", "count": 1}]


def test_waiting_since_is_the_oldest_event(x):
    x.build(x.handler())
    x.news("a")
    x.now += MIN
    x.news("b")
    d = x.get()
    assert (d["waiting"], d["waiting_since"]) == (2, "2026-12-22T05:00:00Z")


def test_job_whose_event_is_gone_is_still_shown(x):
    x.build()
    x.jobs.write(JobRow("j", "khong-co", "A", "1", JobState.DEAD, 1, x.now, "X"))
    [j] = x.get()["dead"]
    assert (j["job_type"], j["event_type"], j["subject"]) == ("A", None, None)


def test_jobs_show_current_state_and_dead_ones_apart(x):
    bad = x.handler(job_type="HONG", fatal=(ValueError,), run=lambda e, n: int("SECRET"))
    x.build(x.handler(), bad)
    x.news("a")
    d = x.get()
    assert (d["waiting"], d["waiting_since"]) == (2, "2026-12-22T05:00:00Z")
    x.now += MIN
    x.jr.run_once()
    d = x.get()
    assert (d["waiting"], d["waiting_since"]) == (0, None)
    assert [(j["job_type"], j["state"], j["error_code"]) for j in d["jobs"]] == [
        ("HONG", "DEAD", "ValueError"), ("A", "SUCCEEDED", None)]
    assert d["dead"] == [d["jobs"][0]]
    assert d["dead"][0]["subject"] == "FED_NEWS:a" and d["dead"][0]["attempt"] == 1
    assert "SECRET" not in str(d) and "result" not in str(d)
    x.now += 7 * 24 * H
    assert x.get()["dead"] == []


def test_stuck_handler_is_shown_until_it_finishes(x):
    gate = threading.Event()
    slow = x.handler(run=lambda e, n: gate.wait(10) and {}, deadline=0.05 * SEC)
    x.build(slow, x.handler(job_type="B"))
    x.news("a")
    x.jr.run_once()
    assert [(h["job_type"], h["stuck"]) for h in x.get()["handlers"]] == [
        ("A", True), ("B", False)]
    t = x.jr._stuck["A"]
    gate.set()
    t.join(5)
    assert not x.get()["handlers"][0]["stuck"]


def test_job_loop_error_is_shown(x, monkeypatch):
    x.build(x.handler())
    monkeypatch.setattr(type(x.jobs), "latest", lambda *_: 1 / 0)
    x.jr.run_once()
    monkeypatch.undo()
    assert x.get()["jobs_error"] == "ZeroDivisionError"


def test_running_app_needs_login_and_reports_its_own_scan(pg_repo):
    cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    app = create_app(pg_repo, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=())
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get("/api/orchestrator").status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        for _ in range(100):
            if (d := c.get("/api/orchestrator").json())["scan_status"] == "HEALTHY":
                break
            time.sleep(0.05)
        assert d["scan_status"] == "HEALTHY" and d["handlers"] == [
            {"job_type": "TECHNICAL", "version": "technical-2", "stuck": False},
            {"job_type": "REGIME", "version": "regime-2", "stuck": False},
            {"job_type": "EVENT", "version": "event-1", "stuck": False},
            {"job_type": "POSITIONING", "version": "positioning-1", "stuck": False},
            {"job_type": "NEWS", "version": "news-1", "stuck": False},
            {"job_type": "STRATEGY", "version": "breakout-1", "stuck": False},
            {"job_type": "STRATEGY_REVERSAL", "version": "reversal-1", "stuck": False},
            {"job_type": "STRATEGY_RANGE", "version": "range-1", "stuck": False}]
