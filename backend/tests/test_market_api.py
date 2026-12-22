"""DSH-02: API nến — đúng chữ số, chỉ nến đã biết, tham số chặt."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, Timeframe
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ingestion.candles import Series
from crypto_trading.storage.candles import CandleStore
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_candles import REAL, H, S, T, row

GET = "/api/market/candles"


@pytest.fixture
def client(pg_repo):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(pg_repo, cfg, binance_env="TESTNET", clock=lambda: T)
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get(GET, params={"symbol": "BTCUSDT", "timeframe": "1h"}).status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        yield c


def ask(c, **kw):
    return c.get(GET, params={"symbol": "BTCUSDT", "timeframe": "1h"} | kw)


def test_exact_strings_and_order(client, pg_repo):
    CandleStore(pg_repo).ingest(S, [row(T - H), REAL], server_time=T, ingested_at=T,
                                backfill=False)
    b = ask(client).json()
    assert (b["env"], b["symbol"], b["timeframe"]) == ("MAINNET", "BTCUSDT", "1h")
    first, last = b["candles"]
    assert first["open"] == "45005.50" and first["volume"] == "7945.307"
    assert first["open_time"] == "2026-12-22T01:00:00Z" < last["open_time"]
    assert len(ask(client, limit=1).json()["candles"]) == 1


def test_only_known_and_only_mainnet(client, pg_repo):
    st = CandleStore(pg_repo)
    late = T + timedelta(minutes=1)
    st.ingest(S, [row(T - H)], server_time=T, ingested_at=late, backfill=False)
    st.ingest(Series(BinanceEnv.TESTNET, "BTCUSDT", Timeframe.H1), [row(T - 2 * H)],
              server_time=T, ingested_at=T, backfill=False)
    assert ask(client).json()["candles"] == []


@pytest.mark.parametrize("kw", [{"symbol": "DOGEUSDT"}, {"symbol": "btcusdt"},
                                {"timeframe": "5m"}, {"limit": 0}, {"limit": 1501}])
def test_bad_params(client, kw):
    assert ask(client, **kw).status_code == 422
