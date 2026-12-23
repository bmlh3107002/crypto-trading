"""Repository cho bảng vận hành chỉ-thêm (DB-03).

Nguồn: gold_trading@72b7dd2 ``storage/repository.py`` (``SqlRepository``: ``safety_history``,
``append_safety(expected_last=)``, ``last_mode``, ``append_mode``, ``append_audit``, ``audit``; khóa
advisory Postgres). Bỏ phần tài khoản / người dùng / MT5 (DEC-07). Thêm: kiểm **xích** sự kiện
(``prev_*_id`` + ``from_*`` phải khớp sự kiện cuối) trong cùng transaction, ``login_events``.

Postgres là môi trường thật; SQLite chỉ để test nhanh logic (không có trigger chỉ-thêm).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, event, insert, select, text
from sqlalchemy.exc import IntegrityError

from crypto_trading.common.enums import SafetyState, TradingMode
from crypto_trading.contracts.records import AuditEntry, LoginEvent, ModeChange, SafetyTransition
from crypto_trading.storage.schema import (
    audit_log,
    login_events,
    metadata,
    mode_changes,
    safety_transitions,
)

#: Trạng thái ngầm định khi chưa có sự kiện nào: an toàn (không cho lệnh mới / không LIVE).
INITIAL_SAFETY = SafetyState.PAUSED
INITIAL_MODE = TradingMode.PAPER

# Khóa advisory theo xích (hằng số tùy ý, chỉ cần khác nhau và cố định).
_LOCK_SAFETY = 7_201_001
_LOCK_MODE = 7_201_002


class StaleStateError(RuntimeError):
    """Sự kiện mới không nối tiếp sự kiện cuối trong DB (tiến trình khác đã ghi trước) → không ghi.
    Bên gọi phải đọc lại trạng thái, không ghi đè."""


def _aware(value: Any) -> Any:
    # SQLite trả datetime không tz (đã ghi là UTC); Postgres trả có tz.
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _row(r: Mapping[str, Any], *, drop: tuple[str, ...] = ("seq",)) -> dict[str, Any]:
    return {k: _aware(v) for k, v in r.items() if k not in drop}

#: Mất mạng tới DB phải thành **lỗi** sau vài giây, không treo tới khi mạng về (đo 2026-12-22: ngắt
#: 25 giây thì truy vấn treo gần 1 phút). Không giới hạn câu lệnh chạy lâu nhưng mạng vẫn tốt.
PG_TIMEOUTS = {"connect_timeout": 3, "tcp_user_timeout": 5000, "keepalives": 1,
               "keepalives_idle": 5, "keepalives_interval": 2, "keepalives_count": 2}


class SqlRepository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.dialect = engine.dialect.name
        if self.dialect == "sqlite":

            @event.listens_for(engine, "connect")
            def _sqlite_setup(dbapi_conn, _):  # pragma: no cover - chỉ SQLite
                dbapi_conn.execute("PRAGMA foreign_keys=ON")

    @classmethod
    def from_url(cls, url: str, *, read_only: bool = False) -> SqlRepository:
        """``read_only``: DB từ chối mọi lệnh ghi trên các kết nối này (chỉ PostgreSQL)."""
        args = dict(PG_TIMEOUTS) if url.startswith("postgresql") else {}
        if read_only:
            args["options"] = "-c default_transaction_read_only=on"
        return cls(create_engine(url, pool_pre_ping=True, connect_args=args))

    def create_all(self) -> None:
        """Chỉ dùng cho test SQLite. Môi trường thật dùng Alembic (có trigger chỉ-thêm)."""
        if self.dialect != "sqlite":
            raise RuntimeError("create_all chỉ dành cho SQLite trong test; Postgres dùng Alembic")
        metadata.create_all(self.engine)

    def healthy(self) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def _lock(self, conn, key: int) -> None:
        if self.dialect == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})

    # --- Safety -------------------------------------------------------------------------------

    def safety_history(self, limit: int = 200) -> list[SafetyTransition]:
        c = safety_transitions.c
        q = select(safety_transitions).order_by(c.seq.desc()).limit(limit)
        with self.engine.connect() as conn:
            rows = conn.execute(q).mappings().all()
        return [SafetyTransition.model_validate(_row(r)) for r in reversed(rows)]

    def last_safety(self) -> SafetyTransition | None:
        h = self.safety_history(limit=1)
        return h[-1] if h else None

    def append_safety(self, t: SafetyTransition) -> None:
        """Ghi một lần chuyển Safety. Bắt buộc ``t.prev_transition_id`` = sự kiện cuối trong DB và
        ``t.from_state`` = trạng thái hiện tại; sai → ``StaleStateError``, không ghi."""
        with self.engine.begin() as conn:
            self.add_safety(conn, t)

    def safety_tail(self, conn: Connection) -> tuple[str | None, SafetyState]:
        """Sự kiện cuối và trạng thái, **giữ khóa** xích tới hết transaction của ``conn``."""
        self._lock(conn, _LOCK_SAFETY)
        c = safety_transitions.c
        last = conn.execute(
            select(c.transition_id, c.to_state).order_by(c.seq.desc()).limit(1)).first()
        return (last[0], SafetyState(last[1])) if last else (None, INITIAL_SAFETY)

    def add_safety(self, conn: Connection, t: SafetyTransition) -> None:
        """Như ``append_safety`` nhưng ghi chung transaction với việc khác."""
        last_id, state = self.safety_tail(conn)
        if t.prev_transition_id != last_id or t.from_state is not state:
            raise StaleStateError(
                f"Safety: sự kiện cuối là {last_id} ({state}), "
                f"sự kiện mới nối {t.prev_transition_id} ({t.from_state})"
            )
        try:
            conn.execute(insert(safety_transitions).values(**t.model_dump()))
        except IntegrityError as e:  # xích bị tiến trình khác chiếm (không có khóa: SQLite)
            raise StaleStateError("Safety: xích sự kiện đã có sự kiện nối tiếp") from e

    # --- Mode ---------------------------------------------------------------------------------

    def last_mode_change(self) -> ModeChange | None:
        c = mode_changes.c
        with self.engine.connect() as conn:
            q = select(mode_changes).order_by(c.seq.desc()).limit(1)
            r = conn.execute(q).mappings().first()
        return ModeChange.model_validate(_row(r)) if r else None

    def last_mode_raw(self) -> str | None:
        """Giá trị ``to_mode`` thô của sự kiện cuối (không ép kiểu) — để quy tắc khởi động xử lý
        cả giá trị lạ một cách an toàn."""
        c = mode_changes.c
        with self.engine.connect() as conn:
            return conn.execute(select(c.to_mode).order_by(c.seq.desc()).limit(1)).scalar()

    def append_mode(self, change: ModeChange) -> None:
        c = mode_changes.c
        with self.engine.begin() as conn:
            self._lock(conn, _LOCK_MODE)
            last = conn.execute(
                select(c.change_id, c.to_mode).order_by(c.seq.desc()).limit(1)
            ).first()
            last_id, raw = (last[0], last[1]) if last else (None, INITIAL_MODE.value)
            if change.prev_change_id != last_id or change.from_mode.value != raw:
                raise StaleStateError(
                    f"Mode: sự kiện cuối là {last_id} ({raw}), "
                    f"sự kiện mới nối {change.prev_change_id} ({change.from_mode})"
                )
            try:
                conn.execute(insert(mode_changes).values(**change.model_dump()))
            except IntegrityError as e:
                raise StaleStateError("Mode: xích sự kiện đã có sự kiện nối tiếp") from e

    # --- Audit / đăng nhập --------------------------------------------------------------------

    def append_audit(self, entry: AuditEntry) -> None:
        with self.engine.begin() as conn:
            values = entry.model_dump()
            # payload ghi dạng JSON thuần (datetime/Decimal → chuỗi) để đọc lại giống hệt.
            values["payload"] = entry.model_dump(mode="json")["payload"]
            conn.execute(insert(audit_log).values(**values))

    def audit(self, limit: int = 100) -> list[AuditEntry]:
        q = select(audit_log).order_by(audit_log.c.seq.desc()).limit(limit)
        with self.engine.connect() as conn:
            rows = conn.execute(q).mappings().all()
        return [AuditEntry.model_validate(_row(r)) for r in rows]

    def append_login(self, e: LoginEvent) -> None:
        with self.engine.begin() as conn:
            conn.execute(insert(login_events).values(**e.model_dump()))

    def login_events(self, limit: int = 100) -> list[LoginEvent]:
        q = select(login_events).order_by(login_events.c.seq.desc()).limit(limit)
        with self.engine.connect() as conn:
            rows = conn.execute(q).mappings().all()
        return [LoginEvent.model_validate(_row(r)) for r in rows]
