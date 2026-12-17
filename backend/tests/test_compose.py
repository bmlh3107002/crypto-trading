"""OPS-01 / OPS-03 / OPS-04 / case 0-C06, 0-C26: docker-compose.yml chạy song song bot vàng an toàn.

Kiểm tĩnh (luôn chạy) + ``docker compose config`` (khi có Docker CLI — không cần daemon).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "docker-compose.yml"
RAW = COMPOSE.read_text(encoding="utf-8")
DOC = yaml.safe_load(RAW)

#: Thứ thuộc bot vàng (gold_trading@72b7dd2 docker-compose.yml) — không được xuất hiện ở đây.
GOLD_PORTS = {"8080", "5432"}
REQUIRED_SECRETS = ("CT_DB_PASSWORD", "CT_BINANCE_ENV", "CT_DASHBOARD_PASSWORD_HASH")
GOOD_ENV = {"CT_DB_PASSWORD": "a" * 24, "CT_BINANCE_ENV": "TESTNET",
            "CT_DASHBOARD_PASSWORD_HASH": "scrypt:32768:8:1:x:y"}


def test_project_and_container_names_are_ct():
    assert DOC["name"] == "crypto-trading"
    for name, svc in DOC["services"].items():
        assert svc.get("container_name", "").startswith("ct-"), name
        if "image" in svc and "build" in svc:
            assert svc["image"].startswith("crypto-trading/"), name


def test_nothing_from_gold_bot():
    # 0-C26: không trùng tiền tố / biến / project / volume của bot vàng.
    for bad in (r"\bgt-", r"\bGT_", r"gold", r"keycloak"):
        assert not re.search(bad, RAW, flags=re.IGNORECASE), bad
    assert all(v.startswith("ct_") for v in DOC["volumes"]), DOC["volumes"]


def test_ports_localhost_only_and_not_gold_ports():
    # OPS-03: chỉ 127.0.0.1, không 0.0.0.0; không đụng 8080 / 5432 của bot vàng.
    published = []
    for name, svc in DOC["services"].items():
        for p in svc.get("ports", []):
            assert isinstance(p, str) and p.startswith("127.0.0.1:"), (name, p)
            published.append((name, p))
    assert [n for n, _ in published] == ["frontend"]  # DB, backend không mở ra máy host
    default_port = re.search(r"\$\{CT_DASHBOARD_PORT:-(\d+)\}", published[0][1]).group(1)
    assert default_port == "8090" and default_port not in GOLD_PORTS
    assert "0.0.0.0" not in RAW.replace("KHÔNG dùng 0.0.0.0", "")


def test_required_secrets_have_no_default():
    # OPS-04: biến bắt buộc dùng ${VAR:?...}; không bao giờ có giá trị mặc định.
    for var in REQUIRED_SECRETS:
        assert re.search(rf"\$\{{{var}:\?", RAW), var
        assert not re.search(rf"\$\{{{var}:-", RAW), var


def test_env_example_has_no_secret_values():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in text.splitlines()
                  if line and not line.startswith("#"))
    for var in ("CT_DB_PASSWORD", "CT_DASHBOARD_PASSWORD_HASH", "CT_BINANCE_API_KEY",
                "CT_BINANCE_API_SECRET"):
        assert values[var] == "", var
    assert values["CT_BINANCE_ENV"] == "TESTNET"
    # Mọi biến compose đọc đều có trong file mẫu.
    used = set(re.findall(r"\$\{(CT_[A-Z_]+)", RAW))
    assert used <= set(values), used - set(values)


def test_env_files_never_enter_images():
    def lines(path: Path) -> set[str]:
        return {ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.startswith("#")}
    root = lines(ROOT / ".dockerignore")
    assert {"**/.env", "**/.env.*", "**/*.env", ".git"} <= root, root
    assert not any(ln.startswith("!") and ln != "!**/.env.example" for ln in root)
    assert {".env", ".env.*"} <= lines(ROOT / "frontend" / ".dockerignore")


def test_backend_no_access_log_with_query():
    ep = (ROOT / "backend" / "scripts" / "entrypoint.sh").read_text(encoding="utf-8")
    code = " ".join(ln for ln in ep.splitlines() if not ln.lstrip().startswith("#"))
    assert "uvicorn" in code and "--no-access-log" in code
    nginx = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    fmt = nginx.split("log_format", 1)[1].split(";", 1)[0]
    assert "$uri" in fmt and "$request_uri" not in fmt and "$args" not in fmt
    assert "$http_cookie" not in fmt


def test_backup_service_and_read_only_mount():
    # DB-04: service backup ghi thư mục sao lưu; backend chỉ ĐỌC (status.json), không mở cổng.
    svc = DOC["services"]
    b = svc["backup"]
    assert b["container_name"] == "ct-backup" and "ports" not in b
    assert b["build"]["context"] == "./ops/backup"
    assert b["volumes"] == ["${CT_BACKUP_DIR:-./backups}:/backups"]
    assert b["environment"]["PGPASSWORD"].startswith("${CT_DB_PASSWORD:?")
    assert b["environment"]["PGDATABASE"] == "crypto_trading"
    assert b["depends_on"]["db"]["condition"] == "service_healthy"
    assert svc["backend"]["volumes"] == ["${CT_BACKUP_DIR:-./backups}:/backups:ro"]
    assert svc["backend"]["environment"]["CT_BACKUP_STATUS_DIR"] == "/backups"
    for name in ("db", "frontend"):
        assert not any("backups" in v for v in svc[name].get("volumes", [])), name


def test_backups_never_in_git_or_images():
    assert "backups/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "backups" in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()


# --- docker compose config (cần Docker CLI, không cần daemon) ------------------------------

needs_docker = pytest.mark.skipif(shutil.which("docker") is None, reason="không có Docker CLI")


def compose_config(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    # Không đọc .env thật của người dùng: --env-file /dev/null + chỉ biến truyền vào.
    base = {k: v for k, v in __import__("os").environ.items()
            if k in ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG")}
    return subprocess.run(
        ["docker", "compose", "--env-file", "/dev/null", "-f", str(COMPOSE), "config",
         "--format", "json"], env={**base, **env}, capture_output=True, text=True, timeout=60)


@needs_docker
@pytest.mark.parametrize("missing", REQUIRED_SECRETS)
def test_compose_refuses_missing_required(missing):
    # 0-C06 ở mức compose: thiếu biến bắt buộc → dừng, báo tên biến.
    r = compose_config({k: v for k, v in GOOD_ENV.items() if k != missing})
    assert r.returncode != 0 and missing in r.stderr


@needs_docker
def test_compose_resolves_with_required_only():
    r = compose_config(GOOD_ENV)
    assert r.returncode == 0, r.stderr
    cfg = json.loads(r.stdout)
    be = cfg["services"]["backend"]["environment"]
    assert be["CT_BINANCE_ENV"] == "TESTNET" and be["CT_PUBLIC_URL"] == "http://localhost:8090"
    port = cfg["services"]["frontend"]["ports"][0]
    assert port["host_ip"] == "127.0.0.1" and port["published"] == "8090"
    assert {s["container_name"] for s in cfg["services"].values()} == {
        "ct-db", "ct-backend", "ct-backup", "ct-frontend"}
