"""ORC-03 (case 2-C32 … 2-C35): chạy lại nhật ký phải ra giống hệt, sai lệch nào cũng phải lộ."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import DBAPIError

from crypto_trading.common.enums import OfficialSource
from crypto_trading.ingestion.sources.fed_news import NewsItem
from crypto_trading.orchestrator import replay as module
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.orchestrator.replay import compare_events, main, replay
from crypto_trading.storage.official import NewsStore
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import event_log, job_log
from tests.test_event_log import Rig as EventRig
from tests.test_jobs import MIN, SEC, T0, H, Rig, ev

NOW = T0 + 3 * H


@pytest.fixture
def x(pg_repo, monkeypatch):
    monkeypatch.setattr(module, "utcnow", lambda: NOW)
    return Rig(pg_repo)


def sql(repo, *stmts):
    """Sửa lén: tắt trigger chỉ-thêm rồi sửa thẳng."""
    with repo.engine.begin() as conn:
        for t in ("event_log", "job_log"):
            conn.execute(text(f"ALTER TABLE {t} DISABLE TRIGGER USER"))
        for s in stmts:
            conn.execute(text(s))


def reads_news(x):
    """Bộ xử lý thật sự đọc dữ liệu theo ``now``: số tin đã biết lúc đó."""
    store = NewsStore(x.repo)
    return x.handler(run=lambda e, now: {
        "n": len(store.latest(OfficialSource.FED_NEWS, as_of=now, limit=99)), "x": 0.1})


def lived(x):
    """Một đoạn chạy thật: tin tới dần, job chạy dần."""
    h = reads_news(x)
    for i, keys in enumerate((("a", "b"), ("c",), ("d",))):
        x.now = T0 + i * MIN
        x.news(*keys)
        x.now += SEC
        x.runner(h).run_once()
    return h


def test_untouched_log_replays_exactly(x, capsys):
    EventRig(x.repo).everything()
    h = lived(x)
    x.events.scan(NOW - 6 * MIN)
    with x.repo.engine.connect() as conn:
        n = len(conn.execute(select(event_log)).all())
    r = replay(x.repo, [h], now=NOW)
    assert (r.problems, r.jobs, r.skipped_jobs) == ([], len([s for s in x.states()
                                                             if s[0] == "SUCCEEDED"]), 0)
    assert r.events == n > 8 and r.jobs >= 4
    # Kết quả tính tại giờ job từng chạy, không phải bây giờ.
    assert {s.result["n"] for s in x.rows() if s.result} > {4}
    assert main([], x.repo, [h]) == 0
    assert "ĐẠT: chạy lại giống hệt" in capsys.readouterr().out


@pytest.mark.parametrize("stmt,word", [
    ("DELETE FROM event_log WHERE subject = 'FED_NEWS:c'", "chỉ có khi chạy lại"),
    ("UPDATE event_log SET occurred_at = occurred_at - interval '1 second' "
     "WHERE subject = 'FED_NEWS:c'", "khác nội dung"),
    ("UPDATE event_log SET payload = '{}' WHERE subject = 'FED_NEWS:c'", "khác nội dung"),
    ("UPDATE event_log SET event_id = 'x', subject = 'FED_NEWS:gia' WHERE subject = 'FED_NEWS:c'",
     "chỉ có ở nhật ký thật"),
    ("UPDATE job_log SET result = '{\"n\": 9, \"x\": 0.1}' WHERE seq = 2", "job ra kết quả khác"),
    ("UPDATE job_log SET at = at - interval '1 hour' WHERE seq = 1",
     "job chạy trước khi biết sự kiện"),
    ("DELETE FROM job_log WHERE seq = 1", "không có lúc bắt đầu"),
    ("UPDATE job_log SET event_id = 'x' WHERE seq = 2", "job không có sự kiện")])
def test_tampering_is_found(x, capsys, stmt, word):
    h = lived(x)
    sql(x.repo, stmt)
    assert main([], x.repo, [h]) == 1
    out = capsys.readouterr().out
    assert word in out and "KHÔNG ĐẠT" in out


def test_second_result_for_one_job_is_found(x):
    h = lived(x)
    first = x.rows()[1]
    sql(x.repo, "DROP INDEX uq_job_log_final", "DROP INDEX uq_job_log_end")
    with x.repo.engine.begin() as conn:
        conn.execute(insert(job_log).values(
            {k: v for k, v in first._mapping.items() if k != "seq"}))
    [p] = replay(x.repo, [h], now=NOW).problems
    assert "hơn một kết quả" in p


def test_data_that_slipped_past_the_scanner_is_found(x):
    lived(x)
    NewsStore(x.repo).write(OfficialSource.FED_NEWS, [NewsItem("sot", "t", "", None, None)],
                            T0 - 48 * H)
    x.events.scan(NOW)  # biết trước mốc quá 1 ngày → bộ quét không thấy
    [p] = replay(x.repo, [], now=NOW).problems
    assert p.startswith("chỉ có khi chạy lại: NEWS_PUBLISHED FED_NEWS:sot")


def test_last_minutes_are_left_out(x):
    lived(x)
    for at in (NOW - 5 * MIN + SEC, NOW):
        NewsStore(x.repo).write(OfficialSource.FED_NEWS,
                                [NewsItem(str(at), "t", "", None, None)], at)
    assert replay(x.repo, [], now=NOW).problems == []
    assert len(replay(x.repo, [], now=NOW + SEC).problems) == 1


def test_what_backend_did_in_the_last_minutes_is_not_a_false_alarm(x):
    h = lived(x)
    x.now = NOW
    x.news("vua-toi")
    x.runner(h).run_once()
    r = replay(x.repo, [h], now=NOW)
    assert (r.problems, r.events, r.jobs) == ([], 4, 4)


def test_result_is_compared_as_stored(x):
    x.news("a")
    x.result = {"cap": (1, 2.0), "ten": "giá"}  # tuple lưu xuống thành list
    x.runner().run_once()
    r = replay(x.repo, [x.handler()], now=NOW)
    assert (r.problems, r.jobs) == ([], 1)


def test_handler_that_is_not_reproducible_is_found(x):
    lived(x)
    n = iter(range(100, 200))
    r = replay(x.repo, [x.handler(run=lambda e, now: {"n": next(n)})], now=NOW)
    assert len(r.problems) == 4 and "kết quả khác" in r.problems[0]


def test_handler_error_on_replay_is_a_problem_without_details(x):
    lived(x)
    x.fail = RuntimeError("postgresql://SECRET")
    r = replay(x.repo, [x.handler()], now=NOW)
    assert len(r.problems) == 4 and "RuntimeError" in r.problems[0]
    assert "SECRET" not in str(r.problems)


@pytest.mark.parametrize("ran,now_have", [("1", "2"), ("2", "1")])
def test_jobs_of_another_version_are_counted_not_checked(x, capsys, ran, now_have):
    x.news("a")
    x.runner(version=ran).run_once()
    x.result = {"khac": 1}
    assert main([], x.repo, [x.handler(version=now_have)]) == 0
    assert "Job tính lại: 0 (bỏ qua 1 job" in capsys.readouterr().out


def test_failed_attempts_are_not_results(x):
    x.news("a")
    x.fail = RuntimeError()
    h = x.handler()
    x.runner(h).run_once()
    x.jobs.write(JobRow("k", "e", "A", "1", JobState.DEAD, 1, T0, "X"))
    assert replay(x.repo, [h], now=NOW).problems == []


def test_order_is_compared_too():
    a, b = ev("a", "1"), ev("b", "1")
    assert compare_events([a, b], [a, b]) == []
    assert compare_events([b, a], [a, b]) == ["cùng sự kiện nhưng khác thứ tự"]


def test_long_list_is_cut(x, capsys):
    x.news(*(f"n{i:02}" for i in range(23)))
    sql(x.repo, "DELETE FROM event_log WHERE subject <> 'FED_NEWS:n00'")
    assert main([], x.repo, []) == 1
    out = capsys.readouterr().out
    assert out.count("  - ") == 20 and "và 2 chỗ khác" in out and "22 chỗ sai khác" in out


# --- không kiểm được thì không được nói ĐẠT ------------------------------------------------------

def test_empty_log_is_not_a_pass(x, capsys):
    assert main([], x.repo, []) == 2
    out = capsys.readouterr().out
    assert "KHÔNG ĐỦ DỮ LIỆU" in out and "  ĐẠT" not in out and "\nĐẠT" not in out


def test_db_error_is_not_a_pass(monkeypatch, capsys):
    monkeypatch.setenv("CT_DATABASE_URL", "postgresql+psycopg://u:SECRET@127.0.0.1:1/x")
    assert main([]) == 2
    got = capsys.readouterr()
    assert "SECRET" not in got.out + got.err and "ĐẠT" not in got.out
    monkeypatch.delenv("CT_DATABASE_URL")
    assert main([]) == 2


def test_error_text_is_never_printed(x, monkeypatch, capsys):
    def boom(*_, **__):
        raise RuntimeError("postgresql://SECRET")
    monkeypatch.setattr(module, "replay", boom)
    assert main([], x.repo, []) == 2
    got = capsys.readouterr()
    assert "SECRET" not in got.out + got.err and "RuntimeError" in got.err


def test_command_opens_the_db_read_only(x, monkeypatch, capsys):
    lived(x)
    url = x.repo.engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("CT_DATABASE_URL", url)
    before = x.rows()
    assert main([]) == 0 and x.rows() == before
    ro = SqlRepository.from_url(url, read_only=True)
    with pytest.raises(DBAPIError, match="read-only"), ro.engine.begin() as conn:
        conn.execute(insert(job_log).values(
            job_id="j", event_id="e", job_type="A", version="1", state="RUNNING", attempt=1,
            at=T0))
    ro.engine.dispose()
    # Lệnh phải tự mở ở chế độ chỉ đọc: bộ xử lý cố ghi thì hỏng, không ghi được.
    seen = []
    monkeypatch.setattr(module, "build_handlers", lambda repo: seen.append(repo) or ())
    main([])
    with seen[0].engine.connect() as conn:
        assert conn.scalar(text("SHOW transaction_read_only")) == "on"


def test_result_stays_the_same_while_backend_keeps_writing(x, monkeypatch):
    """Ghi chen giữa hai lần đọc: ảnh chụp DB không đổi nên không báo sai."""
    lived(x)
    real = module.derive

    def slow(conn, lo, hi):
        NewsStore(x.repo).write(OfficialSource.FED_NEWS,
                                [NewsItem("chen", "t", "", None, None)], T0 + H)
        x.events.scan(T0 + H)
        return real(conn, lo, hi)
    monkeypatch.setattr(module, "derive", slow)
    r = replay(x.repo, [], now=NOW)
    assert r.problems == [] and r.events == 4


def test_margin_covers_a_slow_scan_round():
    assert module.MARGIN >= timedelta(minutes=5)
