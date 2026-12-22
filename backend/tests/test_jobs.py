"""ORC-02 (case 2-C25 … 2-C31): job chạy theo sự kiện."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError

from crypto_trading.common.enums import OfficialSource
from crypto_trading.ingestion.sources.fed_news import NewsItem
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import Handler, JobRow, JobRunner, JobState, job_id, plan
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.official import NewsStore
from crypto_trading.storage.schema import job_log

SEC, MIN, H = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)
T0 = datetime(2026, 12, 22, 5, 0, tzinfo=UTC)
R, OK, F, D = JobState.RUNNING, JobState.SUCCEEDED, JobState.FAILED, JobState.DEAD


class Rig:
    def __init__(self, repo):
        self.repo, self.now = repo, T0
        self.events, self.jobs = EventLogStore(repo), JobLogStore(repo)
        self.calls: list[str] = []
        self.fail: BaseException | None = None
        self.result: object = {"ok": 1}

    def news(self, *keys):
        NewsStore(self.repo).write(OfficialSource.FED_NEWS, [NewsItem(k, "t", "", None, None)
                                                             for k in keys], self.now)
        self.events.scan(self.now)

    def run(self, event, now):
        self.calls.append(event.subject.removeprefix("FED_NEWS:"))
        if self.fail is not None:
            raise self.fail
        return self.result

    def handler(self, **kw):
        base = {"job_type": "A", "version": "1", "wants": lambda e: True, "run": self.run}
        return Handler(**(base | kw))

    def runner(self, *handlers, **kw):
        return JobRunner(self.jobs, self.events, handlers or [self.handler(**kw)],
                         clock=lambda: self.now)

    def rows(self):
        with self.repo.engine.connect() as conn:
            return conn.execute(select(job_log).order_by(job_log.c.seq)).all()

    def states(self):
        return [(r.state, r.attempt, r.error_code) for r in self.rows()]


@pytest.fixture
def x(pg_repo):
    return Rig(pg_repo)


def test_each_event_runs_once_even_after_restart(x):
    x.news("a", "b")
    r = x.runner()
    assert r.run_once() == 2 and r.run_once() == 0
    assert x.runner().run_once() == 0  # bộ chạy mới = khởi động lại
    x.now += H
    x.news("c")
    assert x.runner().run_once() == 1 and x.calls == ["a", "b", "c"]
    assert x.states() == [("RUNNING", 1, None), ("SUCCEEDED", 1, None)] * 3
    assert {r.result["ok"] for r in x.rows() if r.state == "SUCCEEDED"} == {1}


def test_runs_in_the_order_events_became_known_across_job_types(x):
    x.news("b")
    x.now += SEC
    x.news("a")
    seen = []
    hs = [x.handler(job_type=t, run=lambda e, _, t=t: seen.append((e.subject[-1], t)) or {})
          for t in ("Z", "A")]
    x.runner(*hs).run_once()
    assert seen == [("b", "A"), ("b", "Z"), ("a", "A"), ("a", "Z")]


def test_only_wanted_events_run(x):
    x.news("a", "b")
    assert x.runner(wants=lambda e: e.subject.endswith(":b")).run_once() == 1
    assert x.calls == ["b"]


def test_handler_gets_the_event_and_the_time_it_runs(x):
    x.news("a")
    x.now += MIN
    got = []
    x.runner(run=lambda e, now: got.append((e, now)) or {}).run_once()
    assert got == [(x.events.read(as_of=x.now)[0], T0 + MIN)]


def test_retry_waits_longer_each_time_then_gives_up(x):
    x.news("a")
    x.fail = RuntimeError("https://SECRET")
    r = x.runner()
    assert r.run_once() == 1
    for wait in (10, 20):
        at = x.now
        x.now = at + wait * SEC - SEC
        assert r.run_once() == 0
        x.now = at + wait * SEC
        assert r.run_once() == 1
    x.now += H
    assert r.run_once() == 0 and x.runner().run_once() == 0
    e = "RuntimeError"
    assert x.states() == [("RUNNING", 1, None), ("FAILED", 1, e), ("RUNNING", 2, None),
                          ("FAILED", 2, e), ("RUNNING", 3, None), ("DEAD", 3, e)]


def test_backoff_is_capped():
    h = Handler("A", "1", lambda e: True, lambda e, n: {})
    assert [h.backoff(i) / SEC for i in (1, 2, 3, 5, 6, 999)] == [10, 20, 40, 160, 300, 300]


def test_recovers_on_retry(x):
    x.news("a")
    x.fail = RuntimeError()
    r = x.runner()
    r.run_once()
    x.fail, x.now = None, x.now + 10 * SEC
    assert r.run_once() == 1 and x.states()[-1] == ("SUCCEEDED", 2, None)


def test_clock_moved_back_does_not_freeze_retries(x):
    x.news("a")
    x.now += 5 * H
    x.fail = RuntimeError()
    r = x.runner()
    r.run_once()
    x.now -= 4 * H
    assert r.run_once() == 1


def test_one_bad_job_does_not_hold_back_others(x):
    x.news("a", "b")
    bad = x.handler(run=lambda e, n: 1 / 0 if e.subject.endswith("a") else {"b": 1})
    x.runner(bad).run_once()
    assert [s[0] for s in x.states()] == ["RUNNING", "FAILED", "RUNNING", "SUCCEEDED"]


def test_fatal_error_is_not_retried(x):
    x.news("a")
    x.fail = KeyError("x")
    x.runner(fatal=(LookupError,)).run_once()
    assert x.states()[-1] == ("DEAD", 1, "KeyError")


@pytest.mark.parametrize("bad,code", [
    (None, "TypeError"), ([1], "TypeError"), ({"x": float("nan")}, "ValueError"),
    ({"x": object()}, "TypeError"), ({"x": "a" * 17000}, "ValueError")])
def test_unusable_result_is_a_failure(x, bad, code):
    x.news("a")
    x.result = bad
    x.runner().run_once()
    assert x.states()[-1] == ("FAILED", 1, code)


def test_even_system_exit_in_a_handler_is_only_a_failure(x):
    x.news("a")
    x.fail = SystemExit(1)
    x.runner().run_once()
    assert x.states()[-1] == ("FAILED", 1, "SystemExit")


# --- quá hạn -------------------------------------------------------------------------------------

def test_late_result_is_dropped_and_nothing_piles_up(x):
    x.news("a")
    gate, calls = threading.Event(), []

    def slow(e, now):
        calls.append(1)
        gate.wait(10)
        return {"tre": 1}
    slow_h = x.handler(run=slow, deadline=0.05 * SEC)
    r = x.runner(slow_h, x.handler(job_type="B"))
    assert r.run_once() == 2
    assert [s for s in x.states() if s[0] != "RUNNING"] == [
        ("FAILED", 1, "DEADLINE_EXCEEDED"), ("SUCCEEDED", 1, None)]
    x.now += H
    assert r.run_once() == 0 and len(calls) == 1  # lần cũ còn treo → chưa thử lại
    x.news("b")
    assert r.run_once() == 1 and x.calls == ["a", "b"]  # loại job khác vẫn chạy
    t = r._stuck["A"]
    gate.set()
    t.join(5)
    assert len([s for s in x.states() if s[0] == "SUCCEEDED"]) == 2  # kết quả trễ không được ghi
    assert r.run_once() == 2 and len(calls) == 3


# --- backend tắt giữa chừng, DB lỗi --------------------------------------------------------------

def test_killed_half_way_counts_as_an_attempt_and_is_retried_later(x):
    x.news("a")
    [e] = x.events.read(as_of=T0)
    h = x.handler(max_attempts=2)
    x.jobs.write(JobRow(job_id(e, h), e.event_id, "A", "1", R, 1, T0))
    r = x.runner(h)
    x.now += H
    assert r.run_once() == 0 and x.states()[-1] == ("FAILED", 1, "INTERRUPTED")
    x.now += 10 * SEC
    assert r.run_once() == 1 and x.states()[-1] == ("SUCCEEDED", 2, None)


def test_job_that_keeps_killing_the_backend_is_given_up(x):
    x.news("a")
    [e] = x.events.read(as_of=T0)
    h = x.handler()
    for n in (1, 2, 3):
        x.jobs.write(JobRow(job_id(e, h), e.event_id, "A", "1", R, n, x.now))
        assert x.runner(h).run_once() == 0
        x.now += H
    assert x.states()[-1] == ("DEAD", 3, "INTERRUPTED")
    assert x.runner(h).run_once() == 0 and x.calls == []


def test_db_lost_before_saving_the_result(x, monkeypatch, caplog):
    x.news("a")
    r, real = x.runner(), JobLogStore.write

    def broken(self, row):
        if row.state is OK:
            raise RuntimeError("postgresql://SECRET")
        return real(self, row)
    monkeypatch.setattr(JobLogStore, "write", broken)
    caplog.set_level("INFO", logger="crypto_trading.jobs")
    r.run_once()
    monkeypatch.setattr(JobLogStore, "write", real)
    r.run_once()
    x.now += 10 * SEC
    r.run_once()
    assert [s[0] for s in x.states()] == ["RUNNING", "FAILED", "RUNNING", "SUCCEEDED"]
    ours = [y for y in caplog.records if y.name == "crypto_trading.jobs"]
    assert [(y.levelname, y.getMessage()) for y in ours] == [
        ("ERROR", "vòng chạy job"), ("WARNING", "job hỏng"), ("INFO", "vòng chạy job")]
    assert "SECRET" not in str([vars(y) for y in ours])


def test_repeated_failure_of_the_loop_is_logged_once(x, monkeypatch, caplog):
    r = x.runner()
    monkeypatch.setattr(EventLogStore, "read", lambda *a, **k: 1 / 0)
    assert r.run_once() == 0 and r.run_once() == 0
    assert len([y for y in caplog.records if y.name == "crypto_trading.jobs"]) == 1


def test_two_runners_never_both_start_the_same_attempt(x):
    x.news("a")
    [e] = x.events.read(as_of=T0)
    r = x.runner()
    [due] = plan([e], {}, r.handlers, T0)
    assert x.runner()._one(due) == 1 and r._one(due) == 0
    assert x.calls == ["a"]


def test_db_allows_only_one_outcome_per_job(pg_repo):
    s = JobLogStore(pg_repo)
    assert s.write(JobRow("j", "e", "A", "1", OK, 1, T0, None, {}))
    assert not s.write(JobRow("j", "e", "A", "1", OK, 2, T0, None, {}))
    assert not s.write(JobRow("j", "e", "A", "1", D, 2, T0, "X"))
    assert not s.write(JobRow("j", "e", "A", "1", F, 1, T0, "X"))
    assert s.write(JobRow("k", "e", "A", "1", OK, 1, T0, None, {}))


@pytest.mark.parametrize("bad", [
    {"state": "X"}, {"attempt": 0}, {"state": "FAILED"}, {"state": "SUCCEEDED"},
    {"error_code": "X"}, {"result": {}}])
def test_db_refuses_rows_that_make_no_sense(pg_repo, bad):
    ok = {"job_id": "j", "event_id": "e", "job_type": "A", "version": "1", "state": "RUNNING",
          "attempt": 1, "at": T0}
    with pytest.raises(IntegrityError), pg_repo.engine.begin() as conn:
        conn.execute(insert(job_log).values(ok | bad))


# --- chỉ chạy cái mới nhất, đổi phiên bản, sự kiện cũ --------------------------------------------

def ev(subject, version, known=T0, occurred=T0):
    return Event(EventType.CANDLE_CLOSED, subject, version, occurred, known)


def test_latest_only_runs_the_last_known_event_of_each_subject():
    old, new, other = ev("BTC", "1"), ev("BTC", "2"), ev("ETH", "1")
    # Sàn sửa nến cũ: xảy ra trước nhưng biết sau → vẫn phải tính lại.
    fixed = ev("BTC", "1b", T0 + H, T0 - 9 * H)
    h = Handler("A", "1", lambda e: True, lambda e, n: {}, latest_only=True)
    assert [d.event for d in plan([new, old, other], {}, [h], T0)] == [new, other]
    assert [d.event for d in plan([fixed, new, old], {}, [h], T0)] == [fixed]


def test_latest_only_can_group_subjects_that_feed_one_result():
    a, b, other = ev("BTC:OI", "1"), ev("BTC:LS", "1", T0 + SEC), ev("ETH:OI", "1")
    h = Handler("A", "1", lambda e: True, lambda e, n: {}, latest_only=True,
                group=lambda e: e.subject.split(":")[0])
    assert [d.event for d in plan([b, a, other], {}, [h], T0 + SEC)] == [other, b]
    # Số về sau cùng nhóm là lý do chạy lại; số cũ hơn thì không.
    done = {job_id(a, h): JobRow(job_id(a, h), a.event_id, "A", "1", OK, 1, T0)}
    assert [d.event for d in plan([a], done, [h], T0)] == []
    assert [d.event for d in plan([a, b], done, [h], T0 + SEC)] == [b]


def test_latest_only_does_not_go_back_when_the_newest_is_done_or_dead():
    old, new = ev("BTC", "1"), ev("BTC", "2")
    h = Handler("A", "1", lambda e: True, lambda e, n: {}, latest_only=True)
    for state in (OK, D):
        last = {job_id(new, h): JobRow(job_id(new, h), new.event_id, "A", "1", state, 1, T0)}
        assert plan([old, new], last, [h], T0) == []


def test_new_handler_version_runs_recent_events_again(x):
    x.news("a")
    x.runner().run_once()
    assert x.runner(version="2").run_once() == 1
    assert {(r.version, r.state) for r in x.rows()} == {
        (v, s) for v in ("1", "2") for s in ("RUNNING", "SUCCEEDED")}


def test_event_older_than_two_days_is_not_run(x):
    x.news("a")
    x.now += 48 * H
    assert x.runner().run_once() == 0
    x.now -= SEC
    assert x.runner().run_once() == 1


@pytest.mark.parametrize("kw", [
    {"job_type": ""}, {"job_type": "a|b"}, {"job_type": "x" * 33}, {"version": ""},
    {"max_attempts": 0}, {"deadline": timedelta(0)}])
def test_bad_handler_is_refused(kw):
    with pytest.raises(ValueError):
        Handler(**({"job_type": "A", "version": "1", "wants": bool, "run": dict} | kw))


def test_same_job_type_twice_is_refused(x):
    with pytest.raises(ValueError):
        x.runner(x.handler(), x.handler(version="2"))


# --- nối vào luồng nền ---------------------------------------------------------------------------

def test_background_loop_scans_then_runs_and_stops(x):
    NewsStore(x.repo).write(OfficialSource.FED_NEWS, [NewsItem("a", "t", "", None, None)], T0)
    ran = threading.Event()
    runner = x.runner(run=lambda e, n: ran.set() or {})
    s = EventScanner(x.events, runner, clock=lambda: T0)
    s.start()
    assert ran.wait(5)
    s.stop()
    assert "ct-events" not in {t.name for t in threading.enumerate()}
    assert x.states()[-1] == ("SUCCEEDED", 1, None)
    x.news("b")
    assert runner.run_once() == 0


def test_stop_does_not_start_another_job(x):
    x.news("a", "b")
    r = x.runner(run=lambda e, n: r.stop() or {})
    assert r.run_once() == 1
