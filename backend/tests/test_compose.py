"""OPS-01 / OPS-03 / OPS-04 / case 0-C06, 0-C26: docker-compose.yml chạy song song bot vàng an toàn.

Kiểm tĩnh (luôn chạy) + ``docker compose config`` (khi có Docker CLI — không cần daemon).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from crypto_trading.security.password import hash_password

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
                "CT_BINANCE_API_SECRET", "CT_TELEGRAM_BOT_TOKEN", "CT_TELEGRAM_CHAT_ID",
                "CT_ACCOUNT_ENV", "CT_ACCOUNT_API_KEY", "CT_ACCOUNT_API_SECRET",
                "CT_DEMO_TRADE_API_KEY", "CT_DEMO_TRADE_API_SECRET"):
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


# --- bản chạy thật (deploy/, OPS-02) -------------------------------------------------------------

DEPLOY = ROOT / "deploy" / "docker-compose.yml"
DEPLOY_DOC = yaml.safe_load(DEPLOY.read_text(encoding="utf-8"))
GIT = "https://github.com/bmlh3107002/crypto-trading.git#${CT_REF:?"


def test_deploy_compose_matches_root_except_build():
    # Bản chạy thật phải giống hệt bản dev (cổng, biến, volume, healthcheck...), chỉ khác "build".
    def strip(doc):
        d = json.loads(json.dumps(doc))
        for svc in d["services"].values():
            svc.pop("build", None)
        return d
    assert strip(DEPLOY_DOC) == strip(DOC)


def test_deploy_builds_only_from_pinned_commit():
    # Không bao giờ build từ đầu nhánh (có thể chưa qua CI): CT_REF bắt buộc, không mặc định.
    builds = {name: svc["build"] for name, svc in DEPLOY_DOC["services"].items() if "build" in svc}
    assert set(builds) == {"backend", "backup", "frontend"}
    assert builds["backend"]["context"].startswith(GIT)
    assert builds["backend"]["dockerfile"] == "backend/Dockerfile"
    assert builds["backup"]["context"].startswith(GIT) and builds["backup"]["context"].endswith(
        ":ops/backup")
    assert builds["frontend"]["context"].startswith(GIT) and builds["frontend"]["context"].endswith(
        ":frontend")
    raw = DEPLOY.read_text(encoding="utf-8")
    assert "CT_REF:-" not in raw and "#develop" not in raw and "#main" not in raw


@needs_docker
def test_deploy_compose_refuses_without_ct_ref():
    env = {**os.environ, **GOOD_ENV}
    env.pop("CT_REF", None)
    r = subprocess.run(["docker", "compose", "-f", str(DEPLOY), "--env-file", os.devnull,
                        "config", "--format", "json"], capture_output=True, text=True, env=env)
    assert r.returncode != 0 and "CT_REF" in r.stderr
    r = subprocess.run(["docker", "compose", "-f", str(DEPLOY), "--env-file", os.devnull,
                        "config", "--format", "json"], capture_output=True, text=True,
                       env={**env, "CT_REF": "a" * 40})
    assert r.returncode == 0, r.stderr
    ctx = json.loads(r.stdout)["services"]["frontend"]["build"]["context"]
    assert ctx.endswith("#" + "a" * 40 + ":frontend")


# --- canh app: nhóm riêng (NTF-07) ----------------------------------------------------------------

WATCH = ROOT / "docker-compose.canh-app.yml"
WATCH_DOC = yaml.safe_load(WATCH.read_text(encoding="utf-8"))


def test_watchdog_survives_stopping_the_app_group():
    # Cùng project thì tắt nhóm app là tắt luôn phần canh: phải khác tên, không nối mạng hay phụ
    # thuộc sang nhóm kia.
    assert WATCH_DOC["name"] != DOC["name"]
    [svc] = WATCH_DOC["services"].values()
    assert not {"depends_on", "networks", "network_mode", "links", "ports"} & set(svc)
    assert "networks" not in WATCH_DOC and svc["restart"] == "unless-stopped"
    names = {s["container_name"] for s in DOC["services"].values()}
    assert svc["container_name"].startswith("ct-") and svc["container_name"] not in names
    assert not set(WATCH_DOC["volumes"]) & set(DOC["volumes"])


def test_watchdog_image_is_local_and_knows_only_what_it_needs():
    [svc] = WATCH_DOC["services"].values()
    assert svc["image"] == DOC["services"]["backend"]["image"] and svc["pull_policy"] == "never"
    assert "build" not in svc and svc["healthcheck"] == {"disable": True}
    assert set(re.findall(r"\$\{(\w+)", WATCH.read_text(encoding="utf-8"))) == {
        "CT_DASHBOARD_PORT", "CT_BINANCE_ENV", "CT_TELEGRAM_BOT_TOKEN", "CT_TELEGRAM_CHAT_ID",
        "CT_HEARTBEAT_URL", "CT_LOG_LEVEL"}
    port = re.search(r"CT_DASHBOARD_PORT:-(\d+)", svc["environment"]["CT_WATCH_URL"]).group(1)
    assert port == re.search(r"CT_DASHBOARD_PORT:-(\d+)", RAW).group(1)


@needs_docker
def test_watchdog_compose_resolves_without_any_env():
    clean = {k: v for k, v in os.environ.items() if not k.startswith("CT_")}
    r = subprocess.run(["docker", "compose", "-f", str(WATCH), "--env-file", os.devnull,
                        "config", "--format", "json"], capture_output=True, text=True, env=clean)
    assert r.returncode == 0, r.stderr


def test_windows_script_encoding_and_safety():
    ps = ROOT / "deploy" / "cap-nhat.ps1"
    raw = ps.read_bytes()
    # Windows PowerShell 5.1 đọc file không BOM theo ANSI → hỏng chữ tiếng Việt.
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in raw and raw.count(b"\n") == raw.count(b"\r\n")
    assert "*.ps1 -text" in (ROOT / ".gitattributes").read_text(encoding="utf-8")
    text = raw.decode("utf-8-sig")
    # Chỉ commit CI xanh; không tự đặt MAINNET; mật khẩu qua stdin; .env không BOM.
    assert "status=success" in text and "ci.yml" in text
    assert "CT_BINANCE_ENV=TESTNET" in text and "CT_BINANCE_ENV=MAINNET" not in text
    assert "ct-hash-password --stdin" in text
    assert "UTF8Encoding($false)" in text
    assert "Set-Content" not in text and "Out-File" not in text  # 5.1 ghi BOM / UTF-16
    # Script phải nhận đúng chuỗi băm mà ct-hash-password in ra. Bản đầu chỉ nhận chữ, số, "_", "-",
    # nên từ chối mọi chuỗi thật (base64 luôn có "=") → không cài được trên máy Windows nào.
    check = re.search(r"-notmatch '(\^scrypt:[^']+)'", text).group(1)
    for salt in (b"\xfb\xff" * 8, b"\x00" * 16, os.urandom(16)):
        assert re.search(check, hash_password("mat-khau-de-thu", n=2**14, salt=salt))
    for bad in ("", "scrypt:32768:8:1", "scrypt:32768:8:1::", "loi: scrypt:1:1:1:a:b",
                "scrypt:1:1:1:a:b c"):
        assert not re.search(check, bad)
    # Thư mục sao lưu tạo trên máy TRƯỚC khi compose chạy (nếu không: nằm trong máy ảo Docker).
    mkdir = text.index("New-Item -ItemType Directory")
    up = text.index("Invoke-Docker compose up -d")
    assert 0 < mkdir < up
    # Canh app: đúng file có trong repo, chạy sau khi app đã lên, lỗi thì không gọi Fail.
    assert f'$canh = "{WATCH.name}"' in text
    assert up < text.index('Fail "Backend không healthy') < text.index("compose -f $canh up -d")
    assert "Invoke-Docker compose -f $canh" not in text
    # Sao lưu trước khi build bản mới.
    assert text.index("backup.sh once") < text.index("Invoke-Docker compose build")


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="cần PowerShell (runner CI có sẵn)")
@pytest.mark.parametrize(("old", "listed", "skip", "saved", "code"), [
    ("cu", (0, "ct-backup"), False, True, 0),
    ("cu", (1, "failed to connect to the docker API"), False, False, 1),  # Docker tắt giữa chừng
    ("cu", (1, "failed to connect to the docker API"), True, False, 1),
    ("cu", (0, ""), False, False, 1),  # ct-backup đang dừng
    ("cu", (0, ""), True, False, 0),
    ("moi", (0, ""), False, False, 0),  # chạy lại đúng bản đang có
    ("", (0, ""), False, False, 0)])  # cài lần đầu
def test_windows_update_never_skips_the_backup_silently(tmp_path, old, listed, skip, saved, code):
    text = (ROOT / "deploy" / "cap-nhat.ps1").read_bytes().decode("utf-8-sig")
    block = text[text.index("# --- 5. "):text.index("# --- 6. ")]
    script = tmp_path / "thu.ps1"
    script.write_text(f"""$ErrorActionPreference = "Stop"
function Step([string]$m) {{ Write-Host "== $m" }}
function Fail([string]$m) {{ Write-Host "LOI: $m"; exit 1 }}
function Invoke-DockerQuiet {{
    $ps = [pscustomobject]@{{ Code = {listed[0]}; Lines = @("{listed[1]}") }}
    if ($args[0] -eq "ps") {{ return $ps }}
    return [pscustomobject]@{{ Code = 0; Lines = @("DA SAO LUU") }}
}}
$old = "{old}"; $sha = "moi"; $BoQuaSaoLuu = ${str(skip).lower()}
{block}
""", encoding="utf-8-sig")
    r = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", str(script)],
                       capture_output=True, text=True)
    assert (r.returncode, "DA SAO LUU" in r.stdout) == (code, saved), r.stdout + r.stderr
