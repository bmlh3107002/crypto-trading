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
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Table,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from crypto_trading.common.enums import (
    AuditOutcome,
    BinanceEnv,
    EconomicEvent,
    LoginOutcome,
    Metric,
    OfficialSource,
    SafetyState,
    Timeframe,
    TradingMode,
)
from crypto_trading.contracts.execution import Step

metadata = MetaData()

JsonType = JSON().with_variant(JSONB(), "postgresql")
# SQLite chỉ tự tăng với INTEGER PRIMARY KEY; Postgres dùng BIGINT IDENTITY.
SeqId = BigInteger().with_variant(Integer(), "sqlite")

#: Bảng chỉ-thêm: migration gắn trigger chặn UPDATE/DELETE/TRUNCATE cho đúng các bảng này.
APPEND_ONLY_TABLES: tuple[str, ...] = (
    "account_income",
    "account_fills",
    "account_stops",
    "account_entries",
    "safety_transitions",
    "mode_changes",
    "audit_log",
    "login_events",
    "candles",
    "candle_quarantine",
    "spread_minutes",
    "symbol_rules",
    "market_metrics",
    "calendar_events",
    "source_checks",
    "official_news",
    "entry_block_log",
    "event_log",
    "job_log",
    "risk_profiles",
    "notices",
    "notice_log",
    "risk_ledger",
    "trade_decisions",
    "demo_trade_log",
    "demo_profiles",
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

# --- Nến (ING-01) --------------------------------------------------------------------------------
# ``env`` nằm trong khóa chính: nến testnet và mainnet không bao giờ trộn (1-C12). Giá NUMERIC (đúng
# từng chữ số sàn trả). Giá trị đổi → dòng mới với ``revision`` + 1, không sửa dòng cũ.
# Bảng thường, không phải hypertable: H1/H4/D1 của 2 cặp chỉ ~23.000 dòng mỗi năm.
candles = Table(
    "candles",
    metadata,
    Column("env", String(16), nullable=False),
    Column("symbol", String(20), nullable=False),
    Column("timeframe", String(4), nullable=False),
    Column("open_time", DateTime(timezone=True), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("open", Numeric, nullable=False),
    Column("high", Numeric, nullable=False),
    Column("low", Numeric, nullable=False),
    Column("close", Numeric, nullable=False),
    Column("volume", Numeric, nullable=False),
    Column("quote_volume", Numeric, nullable=False),
    Column("trades", BigInteger, nullable=False),
    Column("taker_buy_volume", Numeric, nullable=False),
    Column("taker_buy_quote_volume", Numeric, nullable=False),
    Column("ingested_at", DateTime(timezone=True), nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("flags", JsonType, nullable=False),
    PrimaryKeyConstraint("env", "symbol", "timeframe", "open_time", "revision"),
    CheckConstraint(_in("env", BinanceEnv), name="ck_candles_env"),
    CheckConstraint(_in("timeframe", Timeframe), name="ck_candles_timeframe"),
    CheckConstraint("revision >= 0", name="ck_candles_revision"),
    CheckConstraint(
        "low > 0 AND low <= open AND low <= close AND high >= open AND high >= close",
        name="ck_candles_ohlc",
    ),
)

candle_quarantine = Table(
    "candle_quarantine",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    # Dấu vân tay (env, cặp, khung, lý do, nội dung): cùng một dòng hỏng chỉ lưu một lần.
    Column("fingerprint", String(64), nullable=False, unique=True),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("env", String(16), nullable=False),
    Column("symbol", String(20), nullable=False),
    Column("timeframe", String(4), nullable=False),
    Column("reason", String(64), nullable=False),
    Column("raw", JsonType, nullable=False),
)

# --- Chênh lệch mua / bán mỗi phút (ING-13) ------------------------------------------------------
# Để GĐ6 tính chi phí thật. ``samples`` ~120 / phút khi đủ; ít hơn = phút bị đứt. Phút không có tin
# thì **không có dòng** (không bù).
spread_minutes = Table(
    "spread_minutes",
    metadata,
    Column("env", String(16), nullable=False),
    Column("symbol", String(20), nullable=False),
    Column("minute", DateTime(timezone=True), nullable=False),
    Column("samples", Integer, nullable=False),
    Column("spread_bps_avg", Numeric, nullable=False),
    Column("spread_bps_median", Numeric, nullable=False),
    Column("spread_bps_max", Numeric, nullable=False),
    Column("bid", Numeric, nullable=False),
    Column("ask", Numeric, nullable=False),
    Column("ingested_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("env", "symbol", "minute"),
    CheckConstraint(_in("env", BinanceEnv), name="ck_spread_env"),
    CheckConstraint(
        "samples > 0 AND bid > 0 AND ask > bid AND spread_bps_max >= spread_bps_median",
        name="ck_spread_values",
    ),
)

# --- Bộ lọc sàn có phiên bản (ING-06) ------------------------------------------------------------
# Chỉ thêm dòng khi nội dung **đổi** so với dòng cuối của cùng (env, cặp).
symbol_rules = Table(
    "symbol_rules",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("env", String(16), nullable=False),
    Column("symbol", String(20), nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("rules", JsonType, nullable=False),
    CheckConstraint(_in("env", BinanceEnv), name="ck_rules_env"),
)
Index("ix_symbol_rules_series", symbol_rules.c.env, symbol_rules.c.symbol, symbol_rules.c.seq)

# --- Funding, open interest, long/short (ING-08, ING-09) -----------------------------------------
# Một dòng = một số tại một mốc. ``at``: funding = giờ thu phí; các số còn lại = **cuối** giờ thống
# kê (chụp tại mốc đó). Sàn sửa số → dòng mới với ``revision`` + 1.
market_metrics = Table(
    "market_metrics",
    metadata,
    Column("env", String(16), nullable=False),
    Column("symbol", String(20), nullable=False),
    Column("metric", String(32), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("value", Numeric, nullable=False),
    Column("ingested_at", DateTime(timezone=True), nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("flags", JsonType, nullable=False),
    PrimaryKeyConstraint("env", "symbol", "metric", "at", "revision"),
    CheckConstraint(_in("env", BinanceEnv), name="ck_metrics_env"),
    CheckConstraint(_in("metric", Metric), name="ck_metrics_metric"),
    CheckConstraint("revision >= 0 AND available_at >= at", name="ck_metrics_values"),
)

# --- Lịch kinh tế Mỹ (ING-10) --------------------------------------------------------------------
# Một dòng = một phiên bản của một sự kiện. Dời giờ / biến mất khỏi lịch → dòng mới (``removed``),
# không sửa dòng cũ. ``all_day``: chưa chắc giờ, ``event_at`` = 0:00 giờ New York ngày đó.
_CALENDAR_SOURCES = (OfficialSource.FED_CALENDAR, OfficialSource.BEA_CALENDAR,
                     OfficialSource.BLS_CALENDAR)
calendar_events = Table(
    "calendar_events",
    metadata,
    Column("source", String(32), nullable=False),
    Column("key", String(64), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("event", String(32), nullable=False),
    Column("event_at", DateTime(timezone=True), nullable=False),
    Column("all_day", Boolean, nullable=False),
    Column("removed", Boolean, nullable=False),
    Column("detail", JsonType, nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("source", "key", "revision"),
    CheckConstraint(_in("source", _CALENDAR_SOURCES), name="ck_calendar_source"),
    CheckConstraint(_in("event", EconomicEvent), name="ck_calendar_event"),
    CheckConstraint("revision >= 0", name="ck_calendar_revision"),
)

# --- Các lần tải lịch và tin Fed (EVT-01, NWS-01) ------------------------------------------------
# Một dòng = một lần tải xong hoặc hỏng. Không có bảng này thì về sau không biết được, tại một lúc
# trong quá khứ, "không có tin" là thật hay do nguồn chết. ``error`` trống = tải được.
source_checks = Table(
    "source_checks",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("source", String(32), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("error", String(64)),
    Column("invalid", Boolean, nullable=False),
    CheckConstraint(_in("source", (*_CALENDAR_SOURCES, OfficialSource.FED_NEWS)),
                    name="ck_source_checks_source"),
    CheckConstraint("NOT invalid OR error IS NOT NULL", name="ck_source_checks_invalid"),
)

# --- Tin chính thức (ING-11) ---------------------------------------------------------------------
# ``FED_NEWS``: một dòng = một phiên bản của một bài. ``BINANCE_STATUS``: một dòng = một lần **đổi**
# trạng thái hệ thống, ``title`` = MAINTENANCE / NORMAL. ``BINANCE_NEWS``: một thông báo của sàn,
# ``category`` = mục sàn xếp. ``published_at`` trống = nguồn không ghi.
official_news = Table(
    "official_news",
    metadata,
    Column("source", String(32), nullable=False),
    Column("key", String(64), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("title", String(500), nullable=False),
    Column("summary", String(2000), nullable=False),
    Column("url", String(1000)),
    Column("published_at", DateTime(timezone=True)),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("category", String(100)),
    PrimaryKeyConstraint("source", "key", "revision"),
    CheckConstraint(_in("source", (OfficialSource.FED_NEWS, OfficialSource.BINANCE_STATUS,
                                   OfficialSource.BINANCE_NEWS)),
                    name="ck_news_source"),
    CheckConstraint("revision >= 0", name="ck_news_revision"),
)

# --- Nhật ký chặn mở lệnh mới (FAST-07) ----------------------------------------------------------
# ``START``: backend khởi động (mọi lần chặn trước đó hết hiệu lực, không biết hết lúc nào).
# ``reason`` không ràng buộc theo danh sách: thêm lý do chặn mới không cần migration.
entry_block_log = Table(
    "entry_block_log",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("log_id", String(64), nullable=False, unique=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("reason", String(32)),
    Column("symbol", String(20)),
    Column("event", String(32)),
    Column("until", DateTime(timezone=True)),
    CheckConstraint("kind IN ('START', 'BLOCKED', 'CLEARED')", name="ck_block_log_kind"),
    CheckConstraint("(kind = 'START') = (reason IS NULL)", name="ck_block_log_reason"),
)

# --- Nhật ký sự kiện (ORC-01) --------------------------------------------------------------------
# Suy ra từ các bảng dữ liệu ở trên; ``event_id`` băm từ (loại, chủ thể, phiên bản) nên quét lại
# không sinh thêm. ``event_type`` không ràng buộc theo danh sách: thêm loại mới không cần migration.
event_log = Table(
    "event_log",
    metadata,
    Column("event_id", String(40), primary_key=True),
    Column("event_type", String(32), nullable=False),
    Column("subject", String(128), nullable=False),
    Column("version", String(64), nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("known_at", DateTime(timezone=True), nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("payload", JsonType, nullable=False),
    CheckConstraint("occurred_at <= known_at AND known_at <= recorded_at",
                    name="ck_event_log_times"),
)
Index("ix_event_log_known_at", event_log.c.known_at)

# --- Các lần chạy job (ORC-02) -------------------------------------------------------------------
# Ba chỉ mục duy nhất: mỗi lần thử chỉ bắt đầu một lần, chỉ kết thúc một lần; mỗi job chỉ có một kết
# cục (``SUCCEEDED`` / ``DEAD``) → không bao giờ có hai kết quả cho một job.
job_log = Table(
    "job_log",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("job_id", String(40), nullable=False),
    Column("event_id", String(40), nullable=False),
    Column("job_type", String(32), nullable=False),
    Column("version", String(32), nullable=False),
    Column("state", String(16), nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("error_code", String(64)),
    Column("result", JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")),
    CheckConstraint("state IN ('RUNNING', 'SUCCEEDED', 'FAILED', 'DEAD')",
                    name="ck_job_log_state"),
    CheckConstraint("attempt >= 1", name="ck_job_log_attempt"),
    CheckConstraint("(state IN ('FAILED', 'DEAD')) = (error_code IS NOT NULL)",
                    name="ck_job_log_error"),
    CheckConstraint("(state = 'SUCCEEDED') = (result IS NOT NULL)", name="ck_job_log_result"),
)
Index("ix_job_log_event_id", job_log.c.event_id)
Index("uq_job_log_start", job_log.c.job_id, job_log.c.attempt, unique=True,
      postgresql_where=text("state = 'RUNNING'"), sqlite_where=text("state = 'RUNNING'"))
Index("uq_job_log_end", job_log.c.job_id, job_log.c.attempt, unique=True,
      postgresql_where=text("state <> 'RUNNING'"), sqlite_where=text("state <> 'RUNNING'"))
Index("uq_job_log_final", job_log.c.job_id, unique=True,
      postgresql_where=text("state IN ('SUCCEEDED', 'DEAD')"),
      sqlite_where=text("state IN ('SUCCEEDED', 'DEAD')"))

# --- Hồ sơ rủi ro (RPF-01) -----------------------------------------------------------------------
# Năm số cho lệnh tự đánh bằng tiền thật (DEC-87). Giới hạn trên nằm ở contract.
risk_profiles = Table(
    "risk_profiles",
    metadata,
    Column("version", Integer, primary_key=True, autoincrement=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("actor", String(64), nullable=False),
    Column("paper_capital", Numeric(12, 2), nullable=False),
    Column("risk_percent", Numeric(5, 2), nullable=False),
    Column("max_leverage", Integer, nullable=False),
    Column("daily_loss_percent", Numeric(5, 2), nullable=False),
    Column("weekly_loss_percent", Numeric(5, 2), nullable=False),
    CheckConstraint("version >= 1 AND paper_capital > 0 AND risk_percent > 0 AND max_leverage >= 1 "
                    "AND daily_loss_percent > 0 AND weekly_loss_percent > 0",
                    name="ck_risk_profiles_values"),
)

# --- Sổ rủi ro (LED-01) --------------------------------------------------------------------------
# Mỗi lệnh một dòng giữ chỗ và **một** dòng trả chỗ. ``mode`` chỉ nhận ``PAPER``: vốn giả lập và số
# dư của sàn không được trộn vào một sổ; GĐ9 mở thêm bằng migration.
demo_profiles = Table(
    "demo_profiles",
    metadata,
    Column("version", Integer, primary_key=True, autoincrement=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("actor", String(64), nullable=False),
    Column("paper_capital", Numeric(12, 2), nullable=False),
    Column("risk_percent", Numeric(5, 2), nullable=False),
    Column("max_leverage", Integer, nullable=False),
    Column("daily_loss_percent", Numeric(5, 2), nullable=False),
    Column("weekly_loss_percent", Numeric(5, 2), nullable=False),
    CheckConstraint("version >= 1 AND paper_capital > 0 AND risk_percent > 0 AND max_leverage >= 1 "
                    "AND daily_loss_percent > 0 AND weekly_loss_percent > 0",
                    name="ck_demo_profiles_values"),
)
risk_ledger = Table(
    "risk_ledger",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("mode", String(16), nullable=False),
    Column("trade_id", String(40), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("symbol", String(20), nullable=False),
    Column("side", String(8), nullable=False),
    Column("risk", Numeric(20, 8), nullable=False),
    Column("pnl", Numeric(20, 8)),
    Column("day_stop", Boolean, nullable=False),
    Column("week_stop", Boolean, nullable=False),
    Column("profile_version", Integer),
    Column("reason", String(64)),
    CheckConstraint("mode IN ('PAPER', 'TESTNET')", name="ck_risk_ledger_mode"),
    CheckConstraint("kind IN ('RESERVE', 'RELEASE', 'CLOSE', 'STOP')",
                    name="ck_risk_ledger_kind"),
    CheckConstraint("side IN ('LONG', 'SHORT')", name="ck_risk_ledger_side"),
    CheckConstraint("risk > 0", name="ck_risk_ledger_risk"),
    CheckConstraint("(kind = 'CLOSE') = (pnl IS NOT NULL)", name="ck_risk_ledger_pnl"),
    CheckConstraint("(kind = 'RESERVE') = (profile_version IS NOT NULL)",
                    name="ck_risk_ledger_profile"),
    CheckConstraint("(kind = 'RELEASE') = (reason IS NOT NULL)", name="ck_risk_ledger_reason"),
)
Index("uq_risk_ledger_start", risk_ledger.c.mode, risk_ledger.c.trade_id, unique=True,
      postgresql_where=text("kind = 'RESERVE'"), sqlite_where=text("kind = 'RESERVE'"))
Index("uq_risk_ledger_end", risk_ledger.c.mode, risk_ledger.c.trade_id, unique=True,
      postgresql_where=text("kind <> 'RESERVE'"), sqlite_where=text("kind <> 'RESERVE'"))

# --- Quyết định của cổng duyệt (RSK-04) ----------------------------------------------------------
# Một dòng mỗi lần kết quả của một đề xuất **đổi**. ``body``: nguyên mọi thứ đã dùng để quyết. Một
# đề xuất được duyệt nhiều nhất một lần; dòng duyệt ghi cùng transaction với dòng giữ chỗ trong sổ.
trade_decisions = Table(
    "trade_decisions",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("decision_id", String(64), nullable=False, unique=True),
    Column("mode", String(16), nullable=False),
    Column("proposal_id", String(40), nullable=False),
    Column("strategy", String(32), nullable=False),
    Column("symbol", String(20), nullable=False),
    Column("outcome", String(16), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("body", JsonType, nullable=False),
    CheckConstraint("outcome IN ('APPROVED', 'REFUSED')", name="ck_trade_decisions_outcome"),
)
Index("ix_trade_decisions_proposal", trade_decisions.c.proposal_id, trade_decisions.c.seq)
Index("uq_trade_decisions_approved", trade_decisions.c.proposal_id, unique=True,
      postgresql_where=text("outcome = 'APPROVED'"), sqlite_where=text("outcome = 'APPROVED'"))

# --- Lãi lỗ, phí, funding, nạp rút trên tài khoản người dùng (MAN-05) -----------------------------
# Chép nguyên từng dòng sàn trả, vì sàn chỉ giữ 3 tháng. ``account``: dấu của khóa API, để đổi sang
# tài khoản khác không trộn hai sổ. Số dùng để cảnh báo tính từ lần đọc sàn, không từ bảng này.
account_income = Table(
    "account_income",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("env", String(16), nullable=False),
    Column("account", String(16), nullable=False),
    Column("kind", String(40), nullable=False),
    Column("tran_id", String(40), nullable=False),
    Column("symbol", String(40), nullable=False),
    Column("asset", String(20), nullable=False),
    Column("amount", Numeric(36, 18), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("trade_id", String(40), nullable=False),
    UniqueConstraint("env", "account", "kind", "tran_id", "symbol", "asset", "trade_id",
                     name="uq_account_income_row"),
)
Index("ix_account_income_at", account_income.c.env, account_income.c.account, account_income.c.at)

# --- Nhìn lại lệnh tự đánh (MAN-06) ---------------------------------------------------------------
# ``account_fills``: từng lần khớp. ``account_stops``: SL đã chạm, để đo trượt giá.
account_fills = Table(
    "account_fills",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("env", String(16), nullable=False),
    Column("account", String(16), nullable=False),
    Column("symbol", String(40), nullable=False),
    Column("fill_id", BigInteger, nullable=False),
    Column("order_id", BigInteger, nullable=False),
    Column("buy", Boolean, nullable=False),
    Column("position_side", String(8), nullable=False),
    Column("price", Numeric(36, 18), nullable=False),
    Column("qty", Numeric(36, 18), nullable=False),
    Column("realized", Numeric(36, 18), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("env", "account", "symbol", "fill_id", name="uq_account_fills_row"),
    CheckConstraint("price > 0 AND qty > 0", name="ck_account_fills_positive"),
)

account_stops = Table(
    "account_stops",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("env", String(16), nullable=False),
    Column("account", String(16), nullable=False),
    Column("symbol", String(40), nullable=False),
    Column("algo_id", BigInteger, nullable=False),
    Column("order_id", BigInteger, nullable=False),
    Column("trigger", Numeric(36, 18), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("env", "account", "symbol", "algo_id", name="uq_account_stops_row"),
)

# Lúc bot thấy một lệnh mới mở thì có vướng luật nào không. Ghi lúc đó, không dựng lại về sau: SL đã
# hủy thì sàn chỉ giữ 3 ngày, còn lịch tin và mức lỗ thì đổi theo thời gian.
account_entries = Table(
    "account_entries",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("env", String(16), nullable=False),
    Column("account", String(16), nullable=False),
    Column("symbol", String(40), nullable=False),
    Column("side", String(8), nullable=False),
    Column("seen_at", DateTime(timezone=True), nullable=False),
    Column("detail", JsonType, nullable=False),
    UniqueConstraint("env", "account", "symbol", "side", "seen_at", name="uq_account_entries_row"),
)

# --- Tin gửi Telegram (NTF-01) -------------------------------------------------------------------
# ``notices``: một dòng = một sự việc, ``notice_id`` tất định nên không có hai tin cho một sự việc.
# ``notice_log``: ``SENDING`` ghi **trước** khi gọi mạng. Lần thử cuối là ``SENDING`` mà không có
# kết quả = backend tắt giữa chừng, không biết tin đã tới chưa.
notices = Table(
    "notices",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("notice_id", String(40), nullable=False, unique=True),
    Column("kind", String(32), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("body", String(3000), nullable=False),
    Column("urgent", Boolean, nullable=False),
    Column("expires_at", DateTime(timezone=True)),
    Column("closes", String(40)),
    CheckConstraint("expires_at IS NULL OR expires_at > at", name="ck_notices_expiry"),
)

notice_log = Table(
    "notice_log",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("notice_id", String(40), nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("state", String(16), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("error_code", String(64)),
    Column("uncertain", Boolean, nullable=False),
    Column("message_id", BigInteger),
    CheckConstraint("state IN ('SENDING', 'SENT', 'FAILED', 'DROPPED')",
                    name="ck_notice_log_state"),
    CheckConstraint("attempt >= 1", name="ck_notice_log_attempt"),
    CheckConstraint("(state IN ('FAILED', 'DROPPED')) = (error_code IS NOT NULL)",
                    name="ck_notice_log_error"),
    CheckConstraint("(state = 'SENT') = (message_id IS NOT NULL)", name="ck_notice_log_sent"),
)
Index("uq_notice_log_start", notice_log.c.notice_id, notice_log.c.attempt, unique=True,
      postgresql_where=text("state = 'SENDING'"), sqlite_where=text("state = 'SENDING'"))
Index("uq_notice_log_end", notice_log.c.notice_id, notice_log.c.attempt, unique=True,
      postgresql_where=text("state <> 'SENDING'"), sqlite_where=text("state <> 'SENDING'"))
Index("uq_notice_log_final", notice_log.c.notice_id, unique=True,
      postgresql_where=text("state IN ('SENT', 'DROPPED')"),
      sqlite_where=text("state IN ('SENT', 'DROPPED')"))

# --- Lệnh bot tự đặt trên sàn demo (EXE-03) ------------------------------------------------------
# Mỗi việc đã xảy ra với một lệnh là một dòng. ``SEND`` ghi **trước** khi gửi lệnh vào và chỉ được
# một dòng mỗi lệnh: sàn không chống gửi trùng (thử thật 2026-12-24), chỗ này chống. ``env`` chỉ
# nhận ``TESTNET`` (DEC-79).
demo_trade_log = Table(
    "demo_trade_log",
    metadata,
    Column("seq", SeqId, Identity(), primary_key=True),
    Column("event_id", String(64), nullable=False, unique=True),
    Column("env", String(16), nullable=False),
    Column("trade_id", String(40), nullable=False),
    Column("step", String(16), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("body", JsonType, nullable=False),
    CheckConstraint("env = 'TESTNET'", name="ck_demo_trade_log_env"),
    CheckConstraint(_in("step", Step), name="ck_demo_trade_log_step"),
)
Index("ix_demo_trade_log_trade", demo_trade_log.c.trade_id, demo_trade_log.c.seq)
Index("uq_demo_trade_log_send", demo_trade_log.c.trade_id, unique=True,
      postgresql_where=text("step = 'SEND'"), sqlite_where=text("step = 'SEND'"))
Index("uq_demo_trade_log_closed", demo_trade_log.c.trade_id, unique=True,
      postgresql_where=text("step = 'CLOSED'"), sqlite_where=text("step = 'CLOSED'"))
