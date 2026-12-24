"""Hàng đợi tin Telegram (NTF-01): chỉ thêm, trạng thái hiện tại = dòng cuối. Chỉ PostgreSQL."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert

from crypto_trading.common.time import ensure_utc
from crypto_trading.notify.notice import Notice, Pending
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import notice_log, notices

SENDING, SENT, FAILED, DROPPED = "SENDING", "SENT", "FAILED", "DROPPED"
FINAL = (SENT, DROPPED)


class _Taken(Exception):
    pass


@dataclass(frozen=True)
class LogRow:
    notice_id: str
    attempt: int
    state: str
    at: datetime
    error_code: str | None = None
    uncertain: bool = False
    message_id: int | None = None


def _notice(r) -> Notice:
    return Notice(r.notice_id, r.kind, r.at, r.body, r.urgent, r.expires_at, r.closes)


class Once:
    """Mỗi mã chỉ xếp vào hàng đợi một lần: nhớ trong bộ nhớ, và hỏi DB cho các lần chạy trước. DB
    ghi không được (ổ đầy) thì phần nhớ này vẫn chặn được việc xếp lại mỗi nhịp."""

    def __init__(self, known: Callable[[Sequence[str]], set[str]]) -> None:
        self._known, self._done = known, set[str]()

    def new(self, ids: Sequence[str]) -> set[str]:
        ask = [i for i in ids if i not in self._done]
        if ask:
            self._done |= self._known(ask)
        return {i for i in ask if i not in self._done}

    def done(self, ids: Iterable[str]) -> None:
        self._done.update(ids)


class NoticeStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def add(self, new: Sequence[Notice]) -> int:
        """Thêm vào hàng đợi; sự việc đã có thì bỏ qua. Trả số tin mới."""
        if not new:
            return 0
        with self._engine.begin() as conn:
            got = conn.execute(insert(notices).values([vars(n) for n in new])
                               .on_conflict_do_nothing().returning(notices.c.seq))
            return len(got.all())

    def last_at(self, kind: str) -> datetime | None:
        """Giờ của sự việc loại này xếp hàng gần nhất."""
        c = notices.c
        with self._engine.connect() as conn:
            at = conn.scalar(select(c.at).where(c.kind == kind).order_by(c.seq.desc()).limit(1))
        return ensure_utc(at) if at is not None else None

    def known(self, ids: Sequence[str]) -> set[str]:
        """Những mã đã nằm trong hàng đợi hoặc đã gửi."""
        c = notices.c
        with self._engine.connect() as conn:
            return set(conn.scalars(select(c.notice_id).where(c.notice_id.in_(ids))))

    def opened_since(self, since: datetime, *, exclude: Sequence[str]) -> tuple[int, int]:
        """(số tin cảnh báo, số tin nặng trong đó) từ ``since``; không tính tin báo hết.
        ``exclude``: phần trước dấu ``:`` của loại."""
        c = notices.c
        q = select(func.count(), func.count().filter(c.urgent)).where(
            c.at >= ensure_utc(since), c.closes.is_(None),
            func.split_part(c.kind, ":", 1).not_in(exclude))
        with self._engine.connect() as conn:
            return tuple(conn.execute(q).one())

    def still_open(self, kinds: Sequence[str]) -> list[Notice]:
        """Tin mở sự cố chưa có tin báo hết. ``kinds``: phần trước dấu ``:`` của loại."""
        n, end = notices.c, notices.alias()
        q = (select(notices).where(
                n.closes.is_(None), func.split_part(n.kind, ":", 1).in_(kinds),
                ~select(end.c.seq).where(end.c.closes == n.notice_id).exists())
             .order_by(n.seq))
        with self._engine.connect() as conn:
            return [_notice(r) for r in conn.execute(q)]

    def pending(self) -> list[Pending]:
        """Tin chưa có kết cục, cũ → mới."""
        n, g = notices.c, notice_log.c
        # Lần thử nào có SENDING mà không có kết quả → không rõ tin đã tới chưa.
        ended = notice_log.alias()
        lost = (select(g.seq).where(
            g.notice_id == n.notice_id, g.state == SENDING, ~select(ended.c.seq).where(
                ended.c.notice_id == g.notice_id, ended.c.attempt == g.attempt,
                ended.c.state != SENDING).exists()).correlate(notices).exists())
        doubt = select(g.seq).where(g.notice_id == n.notice_id,
                                    g.uncertain.is_(True)).correlate(notices).exists()
        tries = select(func.coalesce(func.max(g.attempt), 0)).where(
            g.notice_id == n.notice_id).correlate(notices).scalar_subquery()
        done = select(g.seq).where(g.notice_id == n.notice_id,
                                   g.state.in_(FINAL)).correlate(notices).exists()
        q = (select(notices, tries.label("attempts"), or_(lost, doubt).label("unsure"))
             .where(~done).order_by(n.seq))
        with self._engine.connect() as conn:
            return [Pending(_notice(r), r.attempts, r.unsure) for r in conn.execute(q)]

    def write(self, rows: Sequence[LogRow]) -> bool:
        """Ghi tất cả hoặc không ghi gì. ``False``: có dòng đã tồn tại (tiến trình khác đang gửi,
        hoặc ghi lại lần hai)."""
        try:
            with self._engine.begin() as conn:
                got = conn.execute(insert(notice_log).values([vars(r) for r in rows])
                                   .on_conflict_do_nothing().returning(notice_log.c.seq))
                if len(got.all()) != len(rows):
                    raise _Taken  # thoát ra bằng lỗi để cả nhóm bị hủy
        except _Taken:
            return False
        return True

    def last_sent(self) -> datetime | None:
        """Lần Telegram xác nhận đã nhận gần nhất."""
        c = notice_log.c
        with self._engine.connect() as conn:
            at = conn.scalar(select(c.at).where(c.state == SENT).order_by(c.seq.desc()).limit(1))
        return ensure_utc(at) if at is not None else None
