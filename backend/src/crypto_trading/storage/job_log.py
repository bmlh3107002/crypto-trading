"""Nhật ký chạy job (ORC-02): chỉ thêm, trạng thái hiện tại = dòng cuối. Chỉ PostgreSQL."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on, insert

from crypto_trading.common.time import ensure_utc
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import job_log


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
            return {r.job_id: JobRow(r.job_id, r.event_id, r.job_type, r.version,
                                     JobState(r.state), r.attempt, ensure_utc(r.at),
                                     r.error_code, r.result) for r in conn.execute(q)}
