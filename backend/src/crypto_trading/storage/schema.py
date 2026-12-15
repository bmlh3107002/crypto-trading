"""Định nghĩa bảng (DB-01, DB-02). Mọi bảng là **chỉ-thêm**: không UPDATE/DELETE/TRUNCATE (trigger ở
migration), trạng thái hiện tại = sự kiện cuối.

Migration ở ``backend/migrations`` (Alembic) phải khớp file này — test ``test_db_postgres.py`` so
sánh bằng ``alembic.autogenerate.compare_metadata`` trên TimescaleDB thật.

Nguồn: gold_trading@72b7dd2 ``storage/schema.py`` + ``migrations/versions/0001_initial.py`` (bỏ
``account_id``, ``approver``). Thêm: CHECK giá trị enum, xích ``prev_*_id`` duy nhất (kể cả NULL),
bảng ``login_events``, chặn TRUNCATE.
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from crypto_trading.common.enums import AuditOutcome, LoginOutcome, SafetyState, TradingMode

metadata = MetaData()

JsonType = JSON().with_variant(JSONB(), "postgresql")
# SQLite chỉ tự tăng với INTEGER PRIMARY KEY; Postgres dùng BIGINT IDENTITY.
SeqId = BigInteger().with_variant(Integer(), "sqlite")

#: Bảng chỉ-thêm: migration gắn trigger chặn UPDATE/DELETE/TRUNCATE cho đúng các bảng này.
APPEND_ONLY_TABLES: tuple[str, ...] = (
    "safety_transitions",
    "mode_changes",
    "audit_log",
    "login_events",
)


def _in(column: str, enum_cls) -> str:
    values = ", ".join(f"'{m.value}'" for m in enum_cls)
    return f"{column} IN ({values})"


safety_transitions = Table(
    "safety_transitions",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("transition_id", String(64), nullable=False, unique=True),
    Column("prev_transition_id", String(64)),
    Column("from_state", String(16), nullable=False),
    Column("to_state", String(16), nullable=False),
    Column("reason_code", String(64), nullable=False),
    Column("trigger_source", String(64), nullable=False),
    Column("actor", String(64), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("policy_version", String(64), nullable=False),
    CheckConstraint(_in("from_state", SafetyState), name="ck_safety_from_state"),
    CheckConstraint(_in("to_state", SafetyState), name="ck_safety_to_state"),
    CheckConstraint("from_state <> to_state", name="ck_safety_real_change"),
    # Mỗi sự kiện chỉ có một sự kiện nối tiếp; chỉ một sự kiện được là "đầu tiên" (NULL).
    UniqueConstraint(
        "prev_transition_id", name="uq_safety_prev", postgresql_nulls_not_distinct=True
    ),
)

mode_changes = Table(
    "mode_changes",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("change_id", String(64), nullable=False, unique=True),
    Column("prev_change_id", String(64)),
    Column("from_mode", String(16), nullable=False),
    Column("to_mode", String(16), nullable=False),
    Column("reason_code", String(64), nullable=False),
    Column("actor", String(64), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    CheckConstraint(_in("from_mode", TradingMode), name="ck_mode_from_mode"),
    CheckConstraint(_in("to_mode", TradingMode), name="ck_mode_to_mode"),
    CheckConstraint("from_mode <> to_mode", name="ck_mode_real_change"),
    UniqueConstraint("prev_change_id", name="uq_mode_prev", postgresql_nulls_not_distinct=True),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("actor", String(64), nullable=False),
    Column("action", String(64), nullable=False),
    Column("outcome", String(16), nullable=False),
    Column("payload", JsonType, nullable=False),
    Column("detail", String(512)),
    CheckConstraint(_in("outcome", AuditOutcome), name="ck_audit_outcome"),
)
Index("ix_audit_log_at", audit_log.c.at)

login_events = Table(
    "login_events",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("outcome", String(16), nullable=False),
    Column("client", String(64), nullable=False),
    Column("reason_code", String(64)),
    CheckConstraint(_in("outcome", LoginOutcome), name="ck_login_outcome"),
)
Index("ix_login_events_at", login_events.c.at)
