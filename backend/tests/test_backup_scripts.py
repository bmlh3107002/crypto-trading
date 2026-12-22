"""DB-04, case 0-C04, 0-C25: chạy THẬT ``ops/backup`` (image Docker) với TimescaleDB thật.

Cần Docker + ``CT_TEST_DATABASE_URL``; bật bằng ``CT_TEST_DOCKER=1`` (CI job docker bật sẵn).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from crypto_trading.common.enums import SafetyState, TradingMode
from crypto_trading.modes.manager import ModeManager
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.presence import BackendPresence
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.startup import apply_startup

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "crypto-trading/backup:test"
NAME_PREFIX = "crypto_trading-"

pytestmark = pytest.mark.skipif(os.environ.get("CT_TEST_DOCKER") != "1",
                                reason="cần CT_TEST_DOCKER=1 (Docker + TimescaleDB thật)")


@pytest.fixture(scope="session")
def image() -> str:
    r = subprocess.run(["docker", "build", "-q", "-t", IMAGE, str(ROOT / "ops" / "backup")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return IMAGE


@pytest.fixture
def db(pg_url):
    yield pg_url
    u = make_url(pg_url)
    admin = create_engine(u.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        for suffix in ("_khoi_phuc", "_truoc_khoi_phuc"):
            c.execute(text(f'DROP DATABASE IF EXISTS "{u.database}{suffix}" WITH (FORCE)'))
    admin.dispose()


def run(image: str, url: str, backups: Path, *args: str, env: dict[str, str] | None = None,
        password: str | None = None) -> subprocess.CompletedProcess[str]:
    u = make_url(url)
    linux = platform.system() == "Linux"
    cmd = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
           "-v", f"{backups}:/backups",
           "-e", f"PGHOST={'127.0.0.1' if linux else 'host.docker.internal'}",
           "-e", f"PGPORT={u.port}", "-e", f"PGUSER={u.username}",
           "-e", f"PGPASSWORD={password if password is not None else u.password}",
           "-e", f"PGDATABASE={u.database}"]
    if linux:
        cmd += ["--network", "host"]
    for k, v in (env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    return subprocess.run([*cmd, image, *args], capture_output=True, text=True, timeout=300)


def dumps(backups: Path) -> list[str]:
    d = backups / "db"
    return sorted((p.name for p in d.glob(f"{NAME_PREFIX}*.dump")), reverse=True) \
        if d.exists() else []


def repo(url: str) -> SqlRepository:
    return SqlRepository(create_engine(url, poolclass=NullPool))


def db_exists(url: str, name: str) -> bool:
    admin = create_engine(make_url(url).set(database="postgres"), poolclass=NullPool)
    with admin.connect() as c:
        n = c.execute(text("SELECT count(*) FROM pg_database WHERE datname = :d"),
                      {"d": name}).scalar()
        allow = c.execute(text("SELECT datallowconn FROM pg_database WHERE datname = :d"),
                          {"d": make_url(url).database}).scalar()
    admin.dispose()
    assert allow is not False, "DB đích bị bỏ ở trạng thái chặn kết nối"
    return n == 1


def wait_scheduler(url: str, timeout: float = 10.0) -> bool:
    admin = create_engine(make_url(url).set(database="postgres"), poolclass=NullPool)
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            with admin.connect() as c:
                n = c.execute(text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = :d "
                    "AND backend_type = 'TimescaleDB Background Worker Scheduler'"),
                    {"d": make_url(url).database}).scalar()
            if n:
                return True
            time.sleep(0.5)
        return False
    finally:
        admin.dispose()


# --- sao lưu -------------------------------------------------------------------------------------


def test_backup_once_writes_dump_sha_and_status(image, db, tmp_path):
    SafetySupervisor(repo(db), "safety-1").pause("SEED_PAUSE", trigger_source="t", actor="system")
    r = run(image, db, tmp_path, "once")
    assert r.returncode == 0, r.stderr
    (name,) = dumps(tmp_path)
    f = tmp_path / "db" / name
    sha_line = (tmp_path / "db" / f"{name}.sha256").read_text().split()
    assert sha_line == [hashlib.sha256(f.read_bytes()).hexdigest(), name]
    status = json.loads((tmp_path / "status.json").read_text())
    assert status["result"] == "OK" and status["file"] == name and status["count"] == 1
    assert status["interval_hours"] == 24 and status["keep"] == 14
    assert (tmp_path / "db").stat().st_mode & 0o777 == 0o700
    assert (tmp_path / "status.json").stat().st_mode & 0o777 == 0o644
    assert not list((tmp_path / "db").glob(".tmp-*"))
    assert db.split("@")[0].split(":")[-1] not in r.stdout + r.stderr  # không in mật khẩu


def test_rotation_keeps_newest_by_name(image, db, tmp_path):
    for _ in range(3):
        assert run(image, db, tmp_path, "once", env={"CT_BACKUP_KEEP": "2"}).returncode == 0
        time.sleep(1.1)  # tên file theo giây
    names = dumps(tmp_path)
    assert len(names) == 2
    shas = sorted(p.name for p in (tmp_path / "db").glob("*.sha256"))
    assert shas == sorted(f"{n}.sha256" for n in names)
    assert json.loads((tmp_path / "status.json").read_text())["count"] == 2


@pytest.mark.parametrize("var,value", [("CT_BACKUP_KEEP", "0"), ("CT_BACKUP_KEEP", "abc"),
                                       ("CT_BACKUP_INTERVAL_HOURS", "0"),
                                       ("CT_BACKUP_INTERVAL_HOURS", "-1")])
def test_bad_settings_refused_nothing_deleted(image, db, tmp_path, var, value):
    assert run(image, db, tmp_path, "once").returncode == 0
    before = dumps(tmp_path)
    r = run(image, db, tmp_path, "once", env={var: value})
    assert r.returncode == 2 and var in r.stderr
    assert dumps(tmp_path) == before


def test_backup_failure_marks_failed_and_no_valid_file(image, db, tmp_path):
    r = run(image, db, tmp_path, "once", password="sai-mat-khau")
    assert r.returncode != 0
    assert json.loads((tmp_path / "status.json").read_text())["result"] == "FAILED"
    assert dumps(tmp_path) == [] and not list((tmp_path / "db").glob(".tmp-*"))
    assert "sai-mat-khau" not in r.stdout + r.stderr


def test_wrong_database_refused(image, pg_template, tmp_path):
    # DB trống (không phải DB crypto_trading) → bản sao lưu không được mang tên hợp lệ.
    from tests.conftest import drop_database, fresh_database
    url = fresh_database(pg_template, template=None)
    try:
        r = run(image, url, tmp_path, "once")
        assert r.returncode != 0 and dumps(tmp_path) == []
        assert json.loads((tmp_path / "status.json").read_text())["result"] == "FAILED"
    finally:
        drop_database(pg_template, url)


# --- khôi phục -----------------------------------------------------------------------------------


def seed_active_then_backup(image, db, backups):
    s = SafetySupervisor(repo(db), "safety-1")
    s.pause("SEED_PAUSE", trigger_source="t", actor="system")
    s.resume("SEED_RESUME", trigger_source="t", actor="system")
    assert s.state is SafetyState.ACTIVE
    assert run(image, db, backups, "once").returncode == 0
    return repo(db).safety_history()


def test_restore_drill_returns_backup_state_then_startup_pauses(image, db, tmp_path):
    # 0-C04: mất dữ liệu sau bản sao lưu → khôi phục bản gần nhất; khởi động → PAUSED, PAPER.
    backed_up = seed_active_then_backup(image, db, tmp_path)
    SafetySupervisor(repo(db), "safety-1").halt("LATER", trigger_source="t", actor="system")
    r = run(image, db, tmp_path, "restore", "latest")
    assert r.returncode == 0, r.stderr
    assert repo(db).safety_history() == backed_up
    # DB trước khi khôi phục được giữ lại (có sự kiện HALT) để quay về nếu cần.
    old = make_url(db).set(database=make_url(db).database + "_truoc_khoi_phuc")
    old_repo = repo(old.render_as_string(hide_password=False))
    assert old_repo.last_safety().reason_code == "LATER"
    old_repo.engine.dispose()
    assert not db_exists(db, make_url(db).database + "_khoi_phuc")
    # Worker nền TimescaleDB của DB đã khôi phục phải chạy lại (không tự chạy sau khi đổi tên).
    assert wait_scheduler(db), "worker nền TimescaleDB không chạy sau khôi phục"
    # Backend khởi động lại sau khôi phục: quy tắc DB-03.
    result = apply_startup(repo(db))
    assert result.safety is SafetyState.PAUSED and result.mode is TradingMode.PAPER
    assert ModeManager(repo(db)).mode is TradingMode.PAPER


def test_restore_specific_file_by_name(image, db, tmp_path):
    backed_up = seed_active_then_backup(image, db, tmp_path)
    (name,) = dumps(tmp_path)
    SafetySupervisor(repo(db), "safety-1").halt("LATER", trigger_source="t", actor="system")
    assert run(image, db, tmp_path, "restore", name).returncode == 0
    assert repo(db).safety_history() == backed_up


def corrupt(f: Path) -> None:
    data = bytearray(f.read_bytes())
    data[len(data) // 2] ^= 0xFF
    f.write_bytes(bytes(data))


@pytest.mark.parametrize("damage", ["flip_byte", "no_sha", "bad_sha_format", "truncate_fixed_sha",
                                    "tail_cut_fixed_sha", "bad_name", "path_traversal",
                                    "no_backups"])
def test_restore_refuses_damaged_input_db_untouched(image, db, tmp_path, damage):
    # 0-C25: file hỏng → TỪ CHỐI, DB hiện tại không đổi.
    seed_active_then_backup(image, db, tmp_path)
    SafetySupervisor(repo(db), "safety-1").halt("LATER", trigger_source="t", actor="system")
    current = repo(db).safety_history()
    (name,) = dumps(tmp_path)
    f = tmp_path / "db" / name
    sha = tmp_path / "db" / f"{name}.sha256"
    arg = "latest"
    if damage == "flip_byte":
        corrupt(f)
    elif damage == "no_sha":
        sha.unlink()
    elif damage == "bad_sha_format":
        sha.write_text(f"xyz  {name}\n")
    elif damage == "truncate_fixed_sha":  # SHA khớp nhưng file cụt → pg_restore --list đọc lỗi
        f.write_bytes(f.read_bytes()[:200])
        sha.write_text(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {name}\n")
    elif damage == "tail_cut_fixed_sha":
        # Mục lục (đầu file) còn nguyên → qua được pg_restore --list; dữ liệu ở đuôi bị cụt →
        # lỗi GIỮA lúc khôi phục vào DB tạm. DB hiện tại phải nguyên, DB tạm phải được dọn.
        # Cắt vài byte cuối (không theo %): thêm bảng làm mục lục dài ra, cắt theo % sẽ lấn vào nó.
        f.write_bytes(f.read_bytes()[:-24])
        sha.write_text(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {name}\n")
    elif damage == "bad_name":
        arg = "backup.dump"
    elif damage == "path_traversal":
        arg = f"../db/{name}"
    elif damage == "no_backups":
        f.unlink()
    r = run(image, db, tmp_path, "restore", arg)
    assert r.returncode != 0
    if damage == "truncate_fixed_sha":  # bị chặn ở bước kiểm file, trước khi đụng tới DB
        assert "không đọc được file" in r.stderr
    if damage == "tail_cut_fixed_sha":  # qua bước kiểm file, lỗi khi khôi phục vào DB tạm
        assert "pg_restore lỗi" in r.stderr
    assert repo(db).safety_history() == current
    assert not db_exists(db, make_url(db).database + "_khoi_phuc")
    assert not db_exists(db, make_url(db).database + "_truoc_khoi_phuc")


def test_restore_refused_while_backend_running(image, db, tmp_path):
    # 0-C25: backend đang chạy (giữ kết nối "có mặt", pool có thể trống) → TỪ CHỐI.
    seed_active_then_backup(image, db, tmp_path)
    SafetySupervisor(repo(db), "safety-1").halt("LATER", trigger_source="t", actor="system")
    current = repo(db).safety_history()
    p = BackendPresence.from_url(db)
    assert p.acquire()
    try:
        r = run(image, db, tmp_path, "restore", "latest")
    finally:
        p.release()
    assert r.returncode != 0 and "docker compose stop backend" in r.stderr
    assert repo(db).safety_history() == current
    assert not db_exists(db, make_url(db).database + "_khoi_phuc")
    # Dừng backend rồi khôi phục lại → được.
    assert run(image, db, tmp_path, "restore", "latest").returncode == 0


def test_restore_twice_replaces_previous_backup_db(image, db, tmp_path):
    seed_active_then_backup(image, db, tmp_path)
    assert run(image, db, tmp_path, "restore", "latest").returncode == 0
    assert run(image, db, tmp_path, "restore", "latest").returncode == 0
    assert db_exists(db, make_url(db).database + "_truoc_khoi_phuc")


def test_due_uses_name_not_mtime(image, db, tmp_path):
    # Chu kỳ tính theo giờ trong TÊN file (chép / đồng bộ làm đổi giờ sửa file).
    assert run(image, db, tmp_path, "due").stdout.strip() == "yes"  # chưa có bản nào
    old = tmp_path / "db" / f"{NAME_PREFIX}20200101T000000Z.dump"
    old.write_bytes(b"x")
    os.utime(old, None)  # giờ sửa file = bây giờ, nhưng tên nói 2020
    assert run(image, db, tmp_path, "due").stdout.strip() == "yes"
    assert run(image, db, tmp_path, "once").returncode == 0
    assert run(image, db, tmp_path, "due").stdout.strip() == "no"
    assert run(image, db, tmp_path, "due", env={"CT_BACKUP_INTERVAL_HOURS": "1"}) \
        .stdout.strip() == "no"
