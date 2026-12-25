"""DB-01, DB-02 trên **TimescaleDB thật** (case 0-C03, 0-C28): trigger chỉ-thêm, migration khớp
schema, xích sự kiện chịu ghi đồng thời."""

from __future__ import annotations

import threading
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, insert, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.pool import NullPool

from crypto_trading.account.parse import Fill, StopHit
from crypto_trading.account.parse import income as parse_income
from crypto_trading.common.enums import BinanceEnv, Metric, OfficialSource, Side
from crypto_trading.contracts.demo_profile import DemoSettings
from crypto_trading.contracts.risk_profile import RiskSettings
from crypto_trading.ingestion.sources.fed_news import NewsItem
from crypto_trading.notify.notice import Notice
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.storage import notices as notices_store
from crypto_trading.storage.account_income import IncomeStore
from crypto_trading.storage.account_trades import Entry, TradeStore
from crypto_trading.storage.block_log import BlockLogStore, LogRow
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.market_facts import RulesStore, SpreadStore
from crypto_trading.storage.metrics import MetricStore
from crypto_trading.storage.notices import NoticeStore
from crypto_trading.storage.official import CalendarStore, CheckStore, NewsStore
from crypto_trading.storage.repository import SqlRepository, StaleStateError
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.storage.risk_profile import DEMO, RiskProfileStore
from crypto_trading.storage.schema import (
    APPEND_ONLY_TABLES,
    demo_trade_log,
    event_log,
    metadata,
    mode_changes,
    safety_transitions,
    trade_decisions,
)
from tests.conftest import T0, drop_database, fresh_database, migrate
from tests.test_records import mc, st


def seed(repo: SqlRepository) -> None:
    from crypto_trading.contracts.records import AuditEntry, LoginEvent

    repo.append_safety(st())
    repo.append_mode(mc())
    repo.append_audit(AuditEntry(at=T0, actor="system", action="a.b", outcome="NOOP"))
    repo.append_login(LoginEvent(at=T0, outcome="SUCCESS", client="127.0.0.1"))
    from tests.test_candles import S, T, row
    CandleStore(repo).ingest(S, [row(T0), "hỏng"], server_time=T, ingested_at=T, backfill=False)
    from tests.test_market_facts import minute, rules
    SpreadStore(repo).write(BinanceEnv.MAINNET, [minute(T0)], T0)
    RulesStore(repo).save(BinanceEnv.MAINNET, rules(), T0)
    MetricStore(repo).write(BinanceEnv.MAINNET, "BTCUSDT", [(T0, {Metric.OPEN_INTEREST: 1})],
                            ingested_at=T0, backfill_lag=None)
    from tests.test_calendar import entry
    CalendarStore(repo).sync(OfficialSource.BLS_CALENDAR, [entry()], T0)
    CheckStore(repo).write(OfficialSource.BLS_CALENDAR, T0, None, False)
    NewsStore(repo).write(OfficialSource.FED_NEWS, [NewsItem("k", "t", "", None, None)], T0)
    BlockLogStore(repo).write([LogRow("eb_1", T0, "START")])
    event = Event(EventType.CANDLE_CLOSED, "s", "v", T0, T0)
    with repo.engine.begin() as conn:
        conn.execute(insert(event_log).values(
            event_id=event.event_id, event_type="X", subject="s", version="v", occurred_at=T0,
            known_at=T0, recorded_at=T0, payload={}))
    JobLogStore(repo).write(JobRow("j", event.event_id, "X", "1", JobState.RUNNING, 1, T0))
    RiskProfileStore(repo).save(
        RiskSettings(paper_capital=1000, risk_percent=2, max_leverage=30,
                     daily_loss_percent=5, weekly_loss_percent=10), after=0, at=T0,
        actor="user")
    RiskProfileStore(repo, DEMO).save(
        DemoSettings(paper_capital=100, risk_percent=15, max_leverage=50, daily_loss_percent=15,
                     weekly_loss_percent=15), after=0, at=T0, actor="user")
    RiskLedger(repo, clock=lambda: T0).reserve("0" * 40, "BTCUSDT", Side.LONG, Decimal(1))
    with repo.engine.begin() as conn:
        conn.execute(insert(demo_trade_log).values(
            event_id="tr_1", env="TESTNET", trade_id="a", step="SEND", at=T0, body={}))
        conn.execute(insert(trade_decisions).values(
            decision_id="d", mode="PAPER", proposal_id="0" * 40, strategy="x", symbol="BTCUSDT",
            outcome="REFUSED", at=T0, body={}))
    from tests.account_exchange import income
    IncomeStore(repo).add(BinanceEnv.TESTNET, "a", [parse_income(income("1", "COMMISSION", T0))])
    one = Decimal(1)
    TradeStore(repo).add(BinanceEnv.TESTNET, "a",
                         [Fill("BTCUSDT", 1, 1, True, "BOTH", one, one, one, T0)],
                         [StopHit("BTCUSDT", 1, 1, one, T0)])
    TradeStore(repo).add_entry(BinanceEnv.TESTNET, "a", Entry("BTCUSDT", Side.LONG, T0, {}))
    n = Notice("n", "X", T0, "x")
    NoticeStore(repo).add([n])
    NoticeStore(repo).write([notices_store.LogRow(n.notice_id, 1, notices_store.SENDING, T0)])


def test_lost_network_to_db_is_an_error_not_a_hang(pg_repo):
    url = pg_repo.engine.url.render_as_string(hide_password=False)
    with SqlRepository.from_url(url).engine.connect() as conn:
        got = conn.connection.driver_connection.info.get_parameters()
    assert (got["connect_timeout"], got["tcp_user_timeout"], got["keepalives_idle"]) == (
        "3", "5000", "5")


def test_timescaledb_extension_present(pg_repo):
    with pg_repo.engine.connect() as conn:
        v = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'")
        ).scalar()
    assert v is not None


@pytest.mark.parametrize("table", APPEND_ONLY_TABLES)
@pytest.mark.parametrize("stmt", [
    "UPDATE {t} SET {c} = {c}", "DELETE FROM {t}", "TRUNCATE {t}", "TRUNCATE {t} CASCADE",
])
def test_append_only_enforced_by_db(pg_repo, table, stmt):
    # 0-C03: kể cả có quyền SQL trực tiếp cũng không sửa / xóa / làm rỗng được.
    seed(pg_repo)
    with pytest.raises(DBAPIError, match="chỉ-thêm"):
        with pg_repo.engine.begin() as conn:
            column = {"candles": "close", "candle_quarantine": "reason",
                      "spread_minutes": "samples", "symbol_rules": "env",
                      "market_metrics": "value", "calendar_events": "event",
                      "official_news": "title", "event_log": "version",
                      "account_entries": "seen_at"}.get(table, "at")
            conn.execute(text(stmt.format(t=table, c=column)))
    with pg_repo.engine.connect() as conn:
        assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 1


def test_every_table_in_metadata_is_append_only():
    # Thêm bảng mới mà quên trigger → test này đỏ (bảng có trạng thái đổi phải ghi ngoại lệ rõ).
    assert set(metadata.tables) == set(APPEND_ONLY_TABLES)


def test_triggers_exist_for_every_append_only_table(pg_repo):
    with pg_repo.engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT event_object_table, event_manipulation FROM information_schema.triggers"
        )).all()
    got = {(t, op) for t, op in rows}
    for t in APPEND_ONLY_TABLES:
        assert {(t, "UPDATE"), (t, "DELETE")} <= got
    with pg_repo.engine.connect() as conn:
        trunc = conn.execute(text(
            "SELECT tgrelid::regclass::text FROM pg_trigger "
            "WHERE tgname LIKE '%_no_truncate' AND NOT tgisinternal"
        )).scalars().all()
    assert set(trunc) == set(APPEND_ONLY_TABLES)


def test_only_one_first_event_even_bypassing_repository(pg_repo):
    # NULLS NOT DISTINCT: hai sự kiện "đầu tiên" (prev = NULL) không thể cùng tồn tại.
    a, b = st(), st()
    with pg_repo.engine.begin() as conn:
        conn.execute(insert(safety_transitions).values(**a.model_dump()))
    with pytest.raises(IntegrityError):
        with pg_repo.engine.begin() as conn:
            conn.execute(insert(safety_transitions).values(**b.model_dump()))
    x, y = mc(), mc()
    with pg_repo.engine.begin() as conn:
        conn.execute(insert(mode_changes).values(**x.model_dump()))
    with pytest.raises(IntegrityError):
        with pg_repo.engine.begin() as conn:
            conn.execute(insert(mode_changes).values(**y.model_dump()))


def test_no_fork_in_chain_even_bypassing_repository(pg_repo):
    a = st()
    pg_repo.append_safety(a)
    b = st(prev_transition_id=a.transition_id, from_state="ACTIVE", to_state="PAUSED")
    c = st(prev_transition_id=a.transition_id, from_state="ACTIVE", to_state="HALTED")
    with pg_repo.engine.begin() as conn:
        conn.execute(insert(safety_transitions).values(**b.model_dump()))
    with pytest.raises(IntegrityError):
        with pg_repo.engine.begin() as conn:
            conn.execute(insert(safety_transitions).values(**c.model_dump()))


def test_concurrent_appends_only_one_wins(pg_url):
    # Hai tiến trình cùng thấy sự kiện cuối là a và cùng ghi: đúng một bên thắng.
    setup = SqlRepository(create_engine(pg_url, poolclass=NullPool))
    a = st()
    setup.append_safety(a)
    results: list[str] = []
    barrier = threading.Barrier(8)

    def worker(to_state: str) -> None:
        repo = SqlRepository(create_engine(pg_url, poolclass=NullPool))
        t = st(prev_transition_id=a.transition_id, from_state="ACTIVE", to_state=to_state)
        barrier.wait()
        try:
            repo.append_safety(t)
            results.append("ok")
        except StaleStateError:
            results.append("stale")
        finally:
            repo.engine.dispose()

    threads = [threading.Thread(target=worker, args=("PAUSED" if i % 2 else "HALTED",))
               for i in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sorted(results) == ["ok"] + ["stale"] * 7
    assert len(setup.safety_history()) == 2
    setup.engine.dispose()


def test_migration_matches_schema(pg_repo):
    # 0-C28: migration và schema.py không lệch nhau (so trên DB thật).
    with pg_repo.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), metadata)
    assert diff == []


def test_old_profiles_keep_the_limits_they_ran_with(pg_template):  # CL-C78, DEC-87
    url = fresh_database(pg_template, template=None)
    try:
        migrate(url, "0019")
        eng = create_engine(url, poolclass=NullPool)
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO risk_profiles (version, at, actor, paper_capital, risk_percent, "
                "max_leverage) VALUES (1, now(), 'user', 100, 2, 30)"))
        migrate(url)
        store = RiskProfileStore(SqlRepository(eng))
        (old,) = store.history()
        assert (old.paper_capital, old.risk_percent, old.daily_loss_percent,
                old.weekly_loss_percent, old.max_leverage) == (100, 2, 5, 10, 30)
        with pytest.raises(DBAPIError), eng.begin() as conn:  # vẫn chỉ thêm
            conn.execute(text("UPDATE risk_profiles SET daily_loss_percent = 50"))
        with pytest.raises(IntegrityError), eng.begin() as conn:  # không còn giá trị mặc định
            conn.execute(text(
                "INSERT INTO risk_profiles (version, at, actor, paper_capital, risk_percent, "
                "max_leverage) VALUES (2, now(), 'user', 100, 2, 30)"))
        store.save(RiskSettings(paper_capital=100, risk_percent=100, max_leverage=125,
                                daily_loss_percent=100, weekly_loss_percent=100),
                   after=1, at=T0, actor="user")
        eng.dispose()
        from alembic import command
        from alembic.config import Config
        cfg = Config("alembic.ini")
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.downgrade(cfg, "0019")
        command.upgrade(cfg, "head")
    finally:
        drop_database(pg_template, url)


def test_migration_downgrade_and_upgrade_again(pg_template):
    url = fresh_database(pg_template, template=None)
    try:
        migrate(url)
        import os

        from alembic import command
        from alembic.config import Config

        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cfg = Config(os.path.join(here, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(here, "migrations"))
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.downgrade(cfg, "base")
        eng = create_engine(url, poolclass=NullPool)
        with eng.connect() as conn:
            left = conn.execute(text(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' "
                "AND table_name <> 'alembic_version'")).scalar()
        assert left == 0
        command.upgrade(cfg, "head")
        repo = SqlRepository(eng)
        seed(repo)
        # Bảng chỉ-thêm đã có dòng của nguồn mới: vẫn lùi một bản rồi lên lại được.
        CheckStore(repo).write(OfficialSource.FED_NEWS, T0, None, False)
        NewsStore(repo).write(OfficialSource.BINANCE_NEWS,
                              [NewsItem("a", "t", "", None, None, "Delisting")], T0)
        command.downgrade(cfg, "0010")
        command.upgrade(cfg, "head")
        eng.dispose()
    finally:
        drop_database(pg_template, url)
