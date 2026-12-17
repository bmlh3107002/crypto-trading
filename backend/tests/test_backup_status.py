"""DB-04: backend đọc status.json của service backup — không có / hỏng → không giả là ổn."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ops.backup_status import STALE_MARGIN, backup_info
from tests.conftest import T0
from tests.test_auth import HASH, PASSWORD, URL


def write(d, **fields):
    base = {"result": "OK", "detail": "", "finished_at": "2026-12-15T00:00:00Z",
            "file": "crypto_trading-20261215T000000Z.dump", "count": 3, "disk_used_pct": 12,
            "interval_hours": 24, "keep": 14}
    base.update(fields)
    (d / "status.json").write_text(json.dumps(base))


def at(dt):
    return lambda: dt


def test_disabled_when_not_configured():
    assert backup_info(None).state == "DISABLED"
    assert backup_info("").state == "DISABLED"


def test_missing_when_no_file(tmp_path):
    assert backup_info(tmp_path).state == "MISSING"
    assert backup_info(tmp_path / "không-có").state == "MISSING"


def test_ok_fields(tmp_path):
    write(tmp_path)
    b = backup_info(tmp_path, at(T0))  # T0 = 2026-12-15 01:00 UTC → 1 giờ sau
    assert (b.state, b.file, b.count, b.interval_hours) == (
        "OK", "crypto_trading-20261215T000000Z.dump", 3, 24)
    assert b.finished_at.isoformat() == "2026-12-15T00:00:00+00:00"


def test_stale_boundary_hand_computed(tmp_path):
    # Chu kỳ 24 giờ + 2 giờ biên = 26 giờ.
    write(tmp_path, finished_at="2026-12-14T00:00:00Z")
    edge = T0.replace(hour=0) + timedelta(hours=2)  # 2026-12-15 02:00 = đúng 26 giờ
    assert STALE_MARGIN == timedelta(hours=2)
    assert backup_info(tmp_path, at(edge)).state == "OK"
    assert backup_info(tmp_path, at(edge + timedelta(seconds=1))).state == "STALE"


def test_stale_uses_interval_from_file(tmp_path):
    write(tmp_path, finished_at="2026-12-14T00:00:00Z", interval_hours=48)
    assert backup_info(tmp_path, at(T0)).state == "OK"


def test_failed(tmp_path):
    write(tmp_path, result="FAILED", file="")
    b = backup_info(tmp_path, at(T0))
    assert b.state == "FAILED" and b.file is None


@pytest.mark.parametrize("content", [
    "không phải json", "[]", "null", '{"result": "OK"}',
    json.dumps({"result": "OK", "finished_at": "hôm qua"}),
    json.dumps({"result": "OK", "finished_at": "2026-12-15T00:00:00"}),  # thiếu múi giờ
    json.dumps({"result": "ok", "finished_at": "2026-12-15T00:00:00Z"}),  # sai chữ hoa
    json.dumps({"result": "MAYBE", "finished_at": "2026-12-15T00:00:00Z"}),
    json.dumps({"result": "OK", "finished_at": "2026-12-16T00:00:00Z"}),  # ở tương lai
    "{" + " " * 5000 + "}",  # quá lớn
])
def test_unreadable_or_nonsense_is_missing_not_ok(tmp_path, content):
    (tmp_path / "status.json").write_text(content)
    assert backup_info(tmp_path, at(T0)).state == "MISSING"


@pytest.mark.parametrize("field,value", [
    ("count", -1), ("count", "3"), ("count", True), ("interval_hours", 0),
    ("interval_hours", 1000), ("file", "x" * 200), ("file", 5),
])
def test_bad_optional_fields_dropped(tmp_path, field, value):
    write(tmp_path, **{field: value})
    b = backup_info(tmp_path, at(T0))
    assert b.state == "OK"
    if field == "interval_hours":
        assert b.interval_hours == 24
    else:
        assert getattr(b, field) is None


def test_status_api_shows_backup(sqlite_file_repo, tmp_path):
    write(tmp_path, result="FAILED")
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(sqlite_file_repo, cfg, binance_env="TESTNET",
                     backup_status_dir=str(tmp_path),
                     disk_paths=(("docker", "/"), ("backup", str(tmp_path))))
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        c.post("/api/auth/login", json={"password": PASSWORD})
        s = c.get("/api/status").json()
    assert s["backup"]["state"] == "FAILED"
    assert [d["name"] for d in s["disks"]] == ["docker", "backup"]
