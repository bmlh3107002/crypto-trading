"""0-C11: bộ quét log container (``ops/scripts/scan_logs.py``) phải bắt được bí mật, và không báo
"sạch" khi thật ra chưa quét được gì."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from urllib.parse import quote

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("scan_logs", ROOT / "ops/scripts/scan_logs.py")
scan_logs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan_logs)

TOKEN = "1234567890:" + "Ab-_9" * 7  # giả
SECRETS = {
    "mật khẩu DB": "c0ffee" * 8,
    "mật khẩu Dashboard": 'Mật khẩu "dài" & lạ/+ 123456789012345',
    "mật khẩu ngắn": 'ab"cd\\ef/1',  # ngắn: phải khớp nguyên cả chuỗi, đúng cách viết
    "token Telegram thật": TOKEN,
    "chat ID": "9876543210",
}
CLEAN = '{"level":"INFO","msg":"binance GET /fapi/v1/time 200"}\n' * 3


@pytest.fixture
def run(tmp_path, capsys):
    def go(*logs: str, secrets: dict[str, str] = SECRETS) -> tuple[int, str]:
        s = tmp_path / "secrets"
        s.write_text("".join(f"{k}={v}\n" for k, v in secrets.items()), encoding="utf-8")
        paths = []
        for i, text in enumerate(logs):
            p = tmp_path / f"s{i}.log"
            p.write_text(text, encoding="utf-8")
            paths.append(str(p))
        code = scan_logs.main(["--secrets", str(s), *paths])
        out = capsys.readouterr()
        return code, out.out + out.err
    return go


def test_clean_logs_pass(run):
    code, out = run(CLEAN, CLEAN)
    assert code == 0 and "sạch: s0.log (3 dòng)" in out and "s1.log" in out


@pytest.mark.parametrize("name", list(SECRETS))
@pytest.mark.parametrize("write", [str, lambda v: quote(v, safe=""), lambda v: json.dumps(v)],
                         ids=["nguyên văn", "trong URL", "trong JSON"])
def test_each_secret_found_and_never_printed(run, name, write):
    value = SECRETS[name]
    code, out = run(CLEAN, CLEAN + f"lỗi gửi tới x/{write(value)}/y\n" + CLEAN)
    assert code == 1
    assert f"LỖI: s1.log dòng 4: lộ {name}" in out and "sạch: s0.log" in out
    for v in SECRETS.values():
        assert v not in out and v[:16] not in out


def test_a_later_clean_log_does_not_hide_a_leak(run):
    code, out = run(CLEAN + SECRETS["chat ID"] + "\n", CLEAN)
    assert code == 1 and "sạch: s1.log" in out


@pytest.mark.parametrize("part", [slice(None, 16), slice(-16, None)])
def test_part_of_a_long_secret_counts(run, part):
    code, out = run(CLEAN + SECRETS["mật khẩu DB"][part] + "...\n")
    assert code == 1 and "lộ mật khẩu DB" in out


@pytest.mark.parametrize("line", [
    "Cookie: __Host-ct_session=abcdEFGH1234",
    "hash scrypt:32768:8:1:abc:def",
    f"POST https://api.telegram.org/bot{TOKEN}/sendMessage",
    f"POST https://api.telegram.org/bot{TOKEN.replace(':', '%3A')}/sendMessage",
    "GET /sapi/v1/account/apiRestrictions?timestamp=1&signature=" + "0a" * 32,
    'headers {"X-MBX-APIKEY": "abcdefgh12345678"}',
    "postgresql+psycopg://ct:matkhau123@db:5432/crypto_trading",
])
def test_unlisted_secret_found_by_its_shape(run, line):
    code, out = run(CLEAN + line + "\n", secrets={"chat ID": "9876543210"})
    assert code == 1 and line not in out


def test_already_masked_values_are_clean(run):
    from crypto_trading.ops.logging import redact
    raw = (f"__Host-ct_session=abcdEFGH1234 scrypt:32768:8:1:abc:def bot{TOKEN}/x "
           f"signature={'0a' * 32} X-MBX-APIKEY: abcdefgh12345678 "
           "postgresql+psycopg://ct:matkhau123@db:5432/x\n")
    assert run(raw)[0] == 1 and run(redact(raw))[0] == 0


@pytest.mark.parametrize("logs,secrets", [
    (("",), SECRETS), ((CLEAN, " \n\n"), SECRETS),  # container không ghi gì: chưa kiểm được
    ((CLEAN,), {}), ((CLEAN,), {"token": ""}), ((CLEAN,), {"token": "ngắn"}),
])
def test_nothing_to_scan_is_not_clean(run, logs, secrets):
    code, out = run(*logs, secrets=secrets)
    assert code == 2 and "KHÔNG QUÉT ĐƯỢC" in out


def test_missing_file_is_not_clean(tmp_path, capsys):
    s = tmp_path / "secrets"
    s.write_text("a=12345678\n")
    assert scan_logs.main(["--secrets", str(s), str(tmp_path / "khong-co.log")]) == 2
    assert scan_logs.main(["--secrets", str(tmp_path / "khong-co"), str(s)]) == 2


def test_ci_scans_every_container_with_every_secret():
    """Thêm container hoặc bí mật mới vào compose mà quên cho vào CI thì đỏ ở đây."""
    import yaml
    ci = (ROOT / "ops/scripts/ci_stack.sh").read_text(encoding="utf-8")
    loop = re.search(r"^for s in ([a-z -]+); do$", ci, re.M).group(1).split()
    services, names = set(), set()
    for f in ("docker-compose.yml", "docker-compose.canh-app.yml"):
        text = (ROOT / f).read_text(encoding="utf-8")
        services |= set(yaml.safe_load(text)["services"])
        names |= set(re.findall(r"\$\{(CT_\w+)", text))
    assert services == {*loop, "canh-app"} and "logs --no-color --no-log-prefix canh-app" in ci
    sensitive = {n for n in names if re.search(r"PASSWORD|TOKEN|CHAT|KEY|SECRET|HEARTBEAT", n)}
    assert sensitive == {"CT_DB_PASSWORD", "CT_DASHBOARD_PASSWORD_HASH", "CT_TELEGRAM_BOT_TOKEN",
                         "CT_TELEGRAM_CHAT_ID", "CT_BINANCE_API_KEY", "CT_BINANCE_API_SECRET",
                         "CT_ACCOUNT_API_KEY", "CT_ACCOUNT_API_SECRET", "CT_HEARTBEAT_URL",
                         "CT_DEMO_TRADE_API_KEY", "CT_DEMO_TRADE_API_SECRET"}
    env = ci[ci.index("write_env() {"):ci.index("\nEOT\n")]
    listed = ci[ci.index('cat > "$WORK/secrets" <<EOT'):]
    listed = listed[:listed.index("\nEOT\n")]
    for n in sensitive:
        var = re.search(rf"^{n}=.*?\$([A-Z_0-9]+)$", env, re.M).group(1)
        assert ("HASH" if var == "1" else var) in re.findall(r"=\$(\w+)$", listed, re.M), n
