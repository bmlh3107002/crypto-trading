"""Nhật ký chạy job (ORC-02): chỉ thêm, trạng thái hiện tại = dòng cuối. Chỉ PostgreSQL."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on, insert

from crypto_trading.common.time import ensure_utc
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import event_log, job_log

#: Mọi kết quả phân tích hết hạn trong vài giờ; cũ hơn chừng này thì coi như không có.
RESULTS_LOOKBACK = timedelta(days=1)


@dataclass(frozen=True)
class RecentJob:
    job_type: str
    version: str
    state: JobState
    attempt: int
    at: datetime
    error_code: str | None
    event_type: str | None
    subject: str | None


def _row(r) -> JobRow:
    return JobRow(r.job_id, r.event_id, r.job_type, r.version, JobState(r.state), r.attempt,
                  ensure_utc(r.at), r.error_code, r.result)


class JobLogStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def write(self, r: JobRow) -> bool:
        """``False``: đã có dòng này, hoặc job đã kết thúc (ràng buộc duy nhất của DB)."""
        with self._engine.begin() as conn:
            got = conn.execute(insert(job_log).values(vars(r) | {"state": r.state.value})
                               .on_conflict_do_nothing().returning(job_log.c.seq))
            return got.first() is not None

    def latest(self, event_ids: Sequence[str]) -> dict[str, JobRow]:
        """Dòng mới nhất của mọi job thuộc các sự kiện này, theo ``job_id``."""
        c = job_log.c
        q = (select(job_log).where(c.event_id.in_(event_ids)).ext(distinct_on(c.job_id))
             .order_by(c.job_id, c.seq.desc()))
        with self._engine.connect() as conn:
            return {r.job_id: _row(r) for r in conn.execute(q)}

    def last_result(self, job_type: str, version: str,
                    symbol: str | None) -> dict[str, Any] | None:
        """Kết quả ghi sau cùng của một cặp (``None``: loại chung mọi cặp), đúng phiên bản này."""
        c = job_log.c
        q = (select(c.result).where(
                c.state == JobState.SUCCEEDED.value, c.job_type == job_type, c.version == version,
                c.result["symbol"].as_string() == symbol)
             .order_by(c.seq.desc()).limit(1))
        with self._engine.connect() as conn:
            return conn.execute(q).scalar_one_or_none()

    def results(self, versions: Mapping[str, str], symbol: str, *,
                as_of: datetime) -> dict[str, JobRow]:
        """Kết quả ghi sau cùng tính tới ``as_of`` của từng loại job (đúng phiên bản), của
        ``symbol`` hoặc chung mọi cặp. Dùng được hay không là việc của bên gọi."""
        c, sym = job_log.c, job_log.c.result["symbol"].as_string()
        q = (select(job_log).where(
                c.state == JobState.SUCCEEDED.value, c.at <= ensure_utc(as_of),
                c.at > ensure_utc(as_of) - RESULTS_LOOKBACK,
                tuple_(c.job_type, c.version).in_(list(versions.items())),
                or_(sym == symbol, sym.is_(None)))
             .ext(distinct_on(c.job_type)).order_by(c.job_type, c.seq.desc()))
        with self._engine.connect() as conn:
            return {r.job_type: _row(r) for r in conn.execute(q)}

    def results_between(self, versions: Mapping[str, str], *, since: datetime,
                        until: datetime) -> list[JobRow]:
        """Mọi kết quả của các loại job này (đúng phiên bản) ghi trong ``since < at <= until``, theo
        thứ tự ghi."""
        c = job_log.c
        q = (select(job_log).where(
                c.state == JobState.SUCCEEDED.value, c.at > ensure_utc(since),
                c.at <= ensure_utc(until),
                tuple_(c.job_type, c.version).in_(list(versions.items()))).order_by(c.seq))
        with self._engine.connect() as conn:
            return [_row(r) for r in conn.execute(q)]

    def recent(self, *, since: datetime, limit: int,
               state: JobState | None = None) -> list[RecentJob]:
        """Trạng thái hiện tại của các job có hoạt động sau ``since``, mới → cũ."""
        c = job_log.c
        last = (select(job_log).where(c.at > ensure_utc(since)).ext(distinct_on(c.job_id))
                .order_by(c.job_id, c.seq.desc())).subquery()
        q = (select(last, event_log.c.event_type, event_log.c.subject)
             .join(event_log, event_log.c.event_id == last.c.event_id, isouter=True)
             .order_by(last.c.seq.desc()).limit(limit))
        if state is not None:
            q = q.where(last.c.state == state.value)
        with self._engine.connect() as conn:
            return [RecentJob(r.job_type, r.version, JobState(r.state), r.attempt,
                              ensure_utc(r.at), r.error_code, r.event_type, r.subject)
                    for r in conn.execute(q)]
