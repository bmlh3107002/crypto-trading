"""MKV-03 (case 4-C10 … 4-C12): lệnh kiểm Gate — lúc nào không có nhận định, vì sao."""

from __future__ import annotations

import random
from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from crypto_trading.fusion import coverage
from crypto_trading.fusion.coverage import gaps, main, report, spans
from crypto_trading.fusion.market_view import OPTIONAL, REQUIRED, VERSIONS, view_at
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.storage.job_log import RESULTS_LOOKBACK, JobLogStore
from crypto_trading.storage.repository import SqlRepository
from tests.test_market_view import BTC, ETH, EVT, MIN, NWS, POS, REG, SEC, TEC, H, T, result

ALL = REQUIRED + OPTIONAL


class Log:
    """Nhật ký giả: chạy mỗi giờ, nửa phút sau giờ đóng nến."""

    def __init__(self):
        self.rows: list[JobRow] = []

    def add(self, name, at, *, symbol=BTC, **over):
        i = f"j{len(self.rows)}"
        self.rows.append(JobRow(i, i, name, VERSIONS[name], JobState.SUCCEEDED, 1, at, None,
                                result(name, at=at, symbol=symbol, **over)))

    def hour(self, i, *, skip=(), late=30 * SEC, **over):
        close = T + i * H
        for n in ALL:
            for s in (BTC, ETH) if n in (TEC, REG, POS) else (BTC,):
                if n not in skip:
                    self.add(n, close + late, symbol=s, **({
                        "as_of": close.isoformat(),
                        "expires_at": (close + H + 2 * MIN).isoformat()} | over))


def log(hours, **over):
    x = Log()
    for i in range(hours):
        x.hour(i, **over)
    return x


def test_normal_running_has_no_gap():
    x = log(6)
    start, end = T + 30 * SEC, T + 6 * H
    found = spans(x.rows, BTC, start, end)
    assert all(s.view.usable for s in found) and gaps(found) == []
    assert (found[0].start, found[-1].end) == (start, end)
    assert all(a.end == b.start for a, b in zip(found, found[1:], strict=False))
    assert len(found) == 6  # mỗi giờ một nhận định mới
    assert report(x.rows, hours=5, now=end) == (0, [
        "Xét 5.0 giờ, từ 2026-12-22T10:00:00+00:00 tới 2026-12-22T15:00:00+00:00",
        "BTCUSDT: có nhận định 100.00% thời gian, trong đó đủ cả năm bản và không có điểm yếu "
        "100.00%",
        "ETHUSDT: có nhận định 100.00% thời gian, trong đó đủ cả năm bản và không có điểm yếu "
        "100.00%", "ĐẠT"])


def test_machine_asleep_shows_as_one_gap_with_every_reason():
    """Máy ngủ từ sau 11:00 tới 13:20: kết quả 11:00 hết hạn lúc 12:02."""
    x = log(3)
    x.hour(4, late=20 * MIN)
    now = T + 5 * H
    (a, b, why), = gaps(spans(x.rows, BTC, T + 30 * SEC, now))
    assert (a, b) == (T + 3 * H + 2 * MIN, T + 4 * H + 20 * MIN)
    assert why == ("TECHNICAL:STALE", "REGIME:STALE", "EVENT:STALE")
    code, lines = report(x.rows, hours=4, now=now)
    assert code == 1 and lines[-1].startswith("KHÔNG ĐẠT: 2 khoảng trống")
    assert ("  - không có nhận định 78 phút, 2026-12-22T12:02:00+00:00 → "
            "2026-12-22T13:20:00+00:00: TECHNICAL:STALE, REGIME:STALE, EVENT:STALE") in lines


def test_a_gap_whose_reason_changes_midway_is_still_one_gap():
    x = log(2)
    at = T + 2 * H + 10 * MIN  # hết hạn lúc 2 giờ 02; 2 giờ 10 mới có riêng bản kỹ thuật
    x.add(TEC, at, as_of=(T + 2 * H).isoformat(), expires_at=(T + 3 * H).isoformat())
    assert gaps(spans(x.rows, BTC, T + H, T + 2 * H + 20 * MIN)) == [
        (T + 2 * H + 2 * MIN, T + 2 * H + 20 * MIN,
         ("TECHNICAL:STALE", "REGIME:STALE", "EVENT:STALE"))]


@pytest.mark.parametrize(("gap", "code"), [(5 * MIN, 1), (5 * MIN - SEC, 0)])
def test_only_a_gap_of_five_minutes_or_more_fails(gap, code):
    x = log(1)
    x.hour(1, late=2 * MIN + gap)
    assert report(x.rows, hours=1, now=T + 2 * H)[0] == code


def test_two_gaps_with_a_good_stretch_between_stay_two():
    x = log(1)
    x.hour(1, late=20 * MIN)
    x.hour(2, late=30 * MIN)
    assert [(a, b) for a, b, _ in gaps(spans(x.rows, BTC, T + MIN, T + 3 * H))] == [
        (T + H + 2 * MIN, T + H + 20 * MIN), (T + 2 * H + 2 * MIN, T + 2 * H + 30 * MIN)]


def test_result_older_than_a_day_stops_counting_at_that_very_moment():
    x = log(1, expires_at=(T + 40 * H).isoformat())
    assert gaps(spans(x.rows, BTC, T + MIN, T + 30 * H)) == [
        (T + 24 * H + 30 * SEC, T + 30 * H,
         ("TECHNICAL:MISSING", "REGIME:MISSING", "EVENT:MISSING"))]


def test_starts_when_the_last_required_analyst_first_ran():
    x = log(3)
    x.rows = [r for r in x.rows if r.job_type != EVT or r.at > T + H]
    code, lines = report(x.rows, hours=72, now=T + 3 * H)
    assert code == 2 and lines[0].startswith("Xét 2.0 giờ, từ 2026-12-22T10:00:30")


def test_missing_optional_is_not_a_gap_but_is_counted():
    x = log(3, skip=(NWS,))
    code, lines = report(x.rows, hours=2, now=T + 3 * H)
    assert code == 0
    assert lines[1].endswith("có nhận định 100.00% thời gian, trong đó đủ cả năm bản và không có "
                             "điểm yếu 0.00%")


def test_one_pair_can_fail_alone():
    x = log(3)
    x.rows = [r for r in x.rows if not (r.job_type == REG and r.result["symbol"] == ETH
                                        and r.at > T + H)]
    code, lines = report(x.rows, hours=2, now=T + 3 * H)
    assert code == 1 and "BTCUSDT: có nhận định 100.00%" in lines[1]
    assert "REGIME:STALE" in lines[3] and lines[-1].startswith("KHÔNG ĐẠT: 1 khoảng")


def test_not_enough_hours_is_never_a_pass():
    x = log(3)
    code, lines = report(x.rows, hours=72, now=T + 3 * H)
    assert code == 2 and lines[-1] == "CHƯA ĐỦ GIỜ: cần 72 giờ. Tới giờ chưa có khoảng trống nào"
    assert lines[0].startswith("Xét 3.0 giờ, từ 2026-12-22T09:00:30")
    assert report([], hours=1, now=T)[0] == 2
    no_event = [r for r in x.rows if r.job_type != EVT]
    assert report(no_event, hours=1, now=T + 3 * H) == (
        2, ["KHÔNG ĐỦ DỮ LIỆU: có bản phân tích bắt buộc chưa chạy lần nào"])
    assert report(x.rows, hours=1, now=T + 30 * SEC)[0] == 2


def test_a_gap_fails_even_before_there_are_enough_hours():
    x = log(1)
    assert report(x.rows, hours=72, now=T + 3 * H)[0] == 1


# --- trên DB thật --------------------------------------------------------------------------------


def write(repo, rows):
    store = JobLogStore(repo)
    assert all(store.write(r) for r in rows)
    return store


def test_agrees_with_asking_at_any_moment(pg_url):
    """Đúng cùng nhận định như hỏi thẳng ``view_at`` ở từng lúc, kể cả ngay trước và đúng mốc."""
    # Hơn nghìn lần hỏi: giữ một kết nối, không mở lại từng lần như ``pg_repo``.
    pg_repo = SqlRepository(create_engine(pg_url, pool_size=1))
    rng, x = random.Random(9), Log()
    for i in range(200):
        n, at = rng.choice(ALL), T + i * 9 * MIN
        x.add(n, at, symbol=rng.choice([BTC, ETH]) if n in (TEC, REG, POS) else BTC,
              status=rng.choice(["HEALTHY"] * 7 + ["STALE", "INVALID"]),
              expires_at=(at + rng.choice([20 * MIN, 2 * H, 40 * H])).isoformat())
    store, end = write(pg_repo, x.rows), T + 30 * H
    rows = store.results_between(VERSIONS, since=T - H, until=end)
    assert rows == x.rows
    seen = set()
    for sym in (BTC, ETH):
        found = spans(rows, sym, T, end)
        assert (found[0].start, found[-1].end) == (T, end)
        for s in found:
            seen.add(s.view.usable)
            for t in (s.start, s.start + (s.end - s.start) * rng.random() * 0.999,
                      s.end - timedelta(microseconds=1)):
                assert view_at(store, sym, t).view_id == s.view.view_id
    assert seen == {True, False}
    pg_repo.engine.dispose()


def test_only_running_versions_and_finished_jobs_in_the_window(pg_repo):
    x = log(1)
    old = JobRow("cũ", "cũ", TEC, "technical-1", JobState.SUCCEEDED, 1, T + MIN, None, {"a": 1})
    dead = JobRow("hỏng", "hỏng", TEC, VERSIONS[TEC], JobState.DEAD, 1, T + MIN, "X")
    store = write(pg_repo, [*x.rows, old, dead])
    at = T + 30 * SEC
    assert store.results_between(VERSIONS, since=at - SEC, until=at) == x.rows
    assert store.results_between(VERSIONS, since=at, until=at + H) == []
    assert store.results_between(VERSIONS, since=at - H, until=at - SEC) == []


def test_command(pg_repo, capsys, monkeypatch):
    x = Log()
    for i in range(-30, 3):  # có kết quả từ trước khoảng cần xét
        x.hour(i)
    write(pg_repo, x.rows)
    assert main(["--hours", "24"], pg_repo, T + 3 * H) == 0
    assert capsys.readouterr().out.endswith("ĐẠT\n")
    assert main([], pg_repo, T + 3 * H) == 2 and "cần 72 giờ" in capsys.readouterr().out
    assert main(["--hours", "24"], pg_repo, T + 5 * H) == 1
    monkeypatch.setattr(coverage, "report", lambda *a, **k: 1 / 0)
    assert main([], pg_repo) == 2
    assert capsys.readouterr().err == "LỖI ZeroDivisionError: không kiểm được\n"
    monkeypatch.delenv(coverage.DB_VAR, raising=False)
    assert main([]) == 2 and coverage.DB_VAR in capsys.readouterr().err


def test_command_only_reads(pg_url, capsys, monkeypatch):
    asked = []

    def open_repo(url, **kw):
        asked.append((url, kw))
        return SqlRepository(create_engine(url, poolclass=NullPool))
    monkeypatch.setattr(coverage.SqlRepository, "from_url", open_repo)
    monkeypatch.setenv(coverage.DB_VAR, pg_url)
    assert main([]) == 2 and "chưa chạy lần nào" in capsys.readouterr().out
    assert asked == [(pg_url, {"read_only": True})]


def test_result_still_alive_from_before_the_window_counts(pg_repo, capsys):
    """Kết quả ghi trước khoảng cần xét mà còn hạn thì vẫn là đầu vào."""
    x = Log()
    x.hour(0, expires_at=(T + 20 * H).isoformat())
    write(pg_repo, x.rows)
    assert main(["--hours", "1"], pg_repo, T + 10 * H) == 0
    assert RESULTS_LOOKBACK == 24 * H


@pytest.mark.parametrize("text", ["0", "-1", "745", "nan", "x"])
def test_bad_hours_are_refused(text, capsys):
    with pytest.raises(SystemExit):
        main(["--hours", text])
    assert "--hours" in capsys.readouterr().err
