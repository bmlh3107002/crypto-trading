"""OPS-06: correlation id + log truy cập không có query string (case 0-C11 mở rộng)."""

from __future__ import annotations

import io
import json
import logging

import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ops.logging import MAX_LOGGED_PATH, configure_logging
from tests.test_auth import HASH, PASSWORD, URL, Clock


@pytest.fixture
def logs():
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    try:
        yield buf
    finally:
        logging.getLogger().handlers.clear()


@pytest.fixture
def client(sqlite_file_repo):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(sqlite_file_repo, cfg, clock=Clock(), binance_env="TESTNET")
    with TestClient(app, base_url=URL, headers={"Origin": URL},
                    raise_server_exceptions=False) as c:
        yield c


def records(buf: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


def access(buf: io.StringIO) -> list[dict]:
    return [r for r in records(buf) if r["logger"] == "crypto_trading.access"]


def test_access_log_has_path_status_but_no_query(client, logs):
    client.get("/api/status?listenKey=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA&x=secretvalue123")
    (rec,) = access(logs)
    assert rec["method"] == "GET"
    assert rec["path"] == "/api/status"
    assert rec["status"] == 401
    assert isinstance(rec["duration_ms"], float)
    assert "secretvalue123" not in logs.getvalue()
    assert "AAAAAAAAAAAAAAAAAAAA" not in logs.getvalue()
    assert "?" not in rec["path"] and "?" not in rec["msg"]


def test_valid_request_id_is_reused_and_returned(client, logs):
    rid = "0123456789abcdef0123456789abcdef"
    resp = client.get("/api/status", headers={"X-Request-ID": rid})
    assert resp.headers["x-request-id"] == rid
    assert access(logs)[0]["correlation_id"] == rid


@pytest.mark.parametrize("bad", ["a" * 65, "có dấu", "x y", "a\tb", "a;b", ""])
def test_bad_request_id_is_replaced(client, logs, bad):
    resp = client.get("/api/status", headers={"X-Request-ID": bad.encode("utf-8")})
    rid = resp.headers["x-request-id"]
    assert rid != bad and len(rid) == 32
    rec = access(logs)[0]
    assert rec["correlation_id"] == rid
    if bad:
        assert bad not in logs.getvalue()


def test_generated_ids_are_unique(client, logs):
    ids = {client.get("/api/status").headers["x-request-id"] for _ in range(5)}
    assert len(ids) == 5


def test_all_log_lines_inside_request_carry_its_id(client, logs):
    @client.app.get("/api/__noisy")
    def noisy():  # route tạm: ghi log nghiệp vụ bên trong request
        logging.getLogger("crypto_trading.test").warning("trong request")
        return {}

    client.post("/api/auth/login", json={"password": PASSWORD})
    resp = client.get("/api/__noisy")
    rid = resp.headers["x-request-id"]
    inside = [r for r in records(logs) if r["msg"] == "trong request"]
    assert len(inside) == 1 and inside[0]["correlation_id"] == rid
    assert [r for r in access(logs) if r["path"] == "/api/__noisy"][0]["correlation_id"] == rid


def test_correlation_id_cleared_after_request(client, logs):
    client.get("/api/status")
    logging.getLogger("crypto_trading.test").info("ngoài request")
    assert records(logs)[-1]["correlation_id"] is None


def test_health_not_logged(client, logs):
    for _ in range(3):
        assert client.get("/api/health").status_code == 200
    assert access(logs) == []


def test_rejected_host_still_logged_with_id(client, logs):
    resp = client.get("/api/status", headers={"Host": "evil.example"})
    assert resp.status_code == 400
    assert resp.headers["x-request-id"]
    (rec,) = access(logs)
    assert rec["status"] == 400


def test_long_path_truncated(client, logs):
    client.get("/api/" + "a" * 5000)
    rec = access(logs)[0]
    assert len(rec["path"]) <= MAX_LOGGED_PATH + 1


def test_unhandled_error_logged_as_500(client, logs):
    @client.app.get("/api/__boom")
    def boom():  # pragma: no cover - chỉ để test
        raise RuntimeError("boom secretvalue999")

    client.post("/api/auth/login", json={"password": PASSWORD})
    resp = client.get("/api/__boom")
    assert resp.status_code == 500
    recs = [r for r in access(logs) if r["path"] == "/api/__boom"]
    assert recs and recs[0]["status"] == 500


def test_secret_in_path_is_redacted(client, logs):
    client.get("/api/x/signature=deadbeefdeadbeef")
    assert "deadbeefdeadbeef" not in logs.getvalue()


def test_single_request_id_header(client, logs):
    resp = client.get("/api/status", headers={"X-Request-ID": "abc"})
    assert resp.headers.get_list("x-request-id") == ["abc"]


def test_middleware_resets_context_in_same_task():
    # TestClient chạy mỗi request trong context riêng nên không thấy rò rỉ; gọi thẳng middleware
    # trong CÙNG một task để chắc id không "dính" sang việc sau.
    import asyncio

    from crypto_trading.ops.logging import CorrelationMiddleware, correlation_id

    seen = {}

    async def app(scope, receive, send):
        seen["inside"] = correlation_id.get()
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def main():
        sent = []

        async def send(m):
            sent.append(m)

        async def receive():
            return {"type": "http.request"}

        mw = CorrelationMiddleware(app)
        scope = {"type": "http", "method": "GET", "path": "/x",
                 "headers": [(b"x-request-id", b"r1")]}
        await mw(scope, receive, send)
        return correlation_id.get(), sent

    after, sent = asyncio.run(main())
    assert seen["inside"] == "r1" and after is None
    assert (b"x-request-id", b"r1") in sent[0]["headers"]
