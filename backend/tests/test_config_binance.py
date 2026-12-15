"""SEC-05 + SEC-03: môi trường Binance tường minh, URL cố định, khóa chỉ từ biến môi trường."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.config import binance as cb
from crypto_trading.ops.logging import _clear_registered_secrets_for_tests, redact
from tests.test_logging_secrets import fake_key

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _clean():
    _clear_registered_secrets_for_tests()
    yield
    _clear_registered_secrets_for_tests()


# --- môi trường ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw,env", [("TESTNET", BinanceEnv.TESTNET),
                                     ("MAINNET", BinanceEnv.MAINNET)])
def test_env_exact(raw, env):
    assert cb.load_binance_env({cb.ENV_VAR: raw}) is env


@pytest.mark.parametrize("env", [{}, {cb.ENV_VAR: ""}])
def test_env_missing_refuses_to_start(env):
    # 0-C06: không có giá trị mặc định ngầm trong code.
    with pytest.raises(cb.ConfigError, match="Thiếu"):
        cb.load_binance_env(env)


@pytest.mark.parametrize("raw", ["testnet", "Mainnet", " MAINNET", "MAINNET\n", "PROD", "LIVE",
                                 "TESTNET,MAINNET"])
def test_env_unknown_refuses_to_start(raw):
    with pytest.raises(cb.ConfigError, match="phải đúng"):
        cb.load_binance_env({cb.ENV_VAR: raw})


def test_endpoints_fixed_and_https():
    t, m = cb.endpoints_for(BinanceEnv.TESTNET), cb.endpoints_for(BinanceEnv.MAINNET)
    assert t.futures_rest == "https://demo-fapi.binance.com"
    assert t.futures_ws == "wss://demo-fstream.binance.com"
    assert t.sapi_rest is None  # testnet không có endpoint kiểm quyền khóa (theo tài liệu)
    assert m.futures_rest == "https://fapi.binance.com"
    assert m.futures_ws == "wss://fstream.binance.com"
    assert m.sapi_rest == "https://api.binance.com"
    for e in (t, m):
        assert e.futures_rest.startswith("https://") and e.futures_ws.startswith("wss://")


def test_testnet_never_points_at_mainnet_hosts():
    # Trộn môi trường (0-C16): URL testnet không bao giờ trùng host mainnet và ngược lại.
    t, m = cb.endpoints_for(BinanceEnv.TESTNET), cb.endpoints_for(BinanceEnv.MAINNET)
    assert not {t.futures_rest, t.futures_ws} & {m.futures_rest, m.futures_ws, m.sapi_rest}


def test_endpoints_cannot_be_overridden_by_env_vars():
    # Không có biến môi trường nào đổi được URL: module không đọc biến nào ngoài 3 biến đã biết.
    src = Path(cb.__file__).read_text(encoding="utf-8")
    assert "os.environ" not in src and "getenv" not in src
    with pytest.raises(TypeError):
        cb.ENDPOINTS[BinanceEnv.MAINNET] = cb.ENDPOINTS[BinanceEnv.TESTNET]  # type: ignore


# --- khóa ---------------------------------------------------------------------------------


def test_credentials_loaded_and_hidden():
    k, s = fake_key(), fake_key()
    c = cb.load_credentials({cb.KEY_VAR: k, cb.SECRET_VAR: s})
    assert c.api_key.reveal() == k and c.api_secret.reveal() == s
    assert k not in repr(c) and s not in repr(c) and k not in str(c.api_key)
    assert k not in redact(f"k={k} s={s}") and s not in redact(f"k={k} s={s}")


@pytest.mark.parametrize("var", [cb.KEY_VAR, cb.SECRET_VAR])
def test_credentials_missing(var):
    env = {cb.KEY_VAR: fake_key(), cb.SECRET_VAR: fake_key()}
    env.pop(var)
    with pytest.raises(cb.ConfigError, match=f"Thiếu {var}"):
        cb.load_credentials(env)


@pytest.mark.parametrize("mangle", [
    lambda k: f'"{k}"', lambda k: f" {k}", lambda k: f"{k}\n", lambda k: k[:20] + " " + k[20:],
    lambda k: k[:31], lambda k: k + "x" * 100, lambda k: k[:-1] + "-",
])
def test_credentials_bad_format_never_echoes_value(mangle):
    k = fake_key()
    bad = mangle(k)
    with pytest.raises(cb.ConfigError) as e:
        cb.load_credentials({cb.KEY_VAR: bad, cb.SECRET_VAR: fake_key()})
    msg = str(e.value)
    assert k[:12] not in msg and bad.strip()[:12] not in msg
    if len(bad) >= 8:
        assert bad not in redact(f"x {bad} y")  # khóa dán thừa ký tự vẫn được che


def test_key_equal_secret_rejected():
    k = fake_key()
    with pytest.raises(cb.ConfigError, match="trùng"):
        cb.load_credentials({cb.KEY_VAR: k, cb.SECRET_VAR: k})


# --- vệ sinh repo -------------------------------------------------------------------------


def _tracked_files() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True,
                             text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("không có git")
    return [f for f in out.splitlines() if f]


def test_no_env_file_committed():
    bad = [f for f in _tracked_files()
           if Path(f).name == ".env" or (Path(f).name.endswith(".env")
                                         and not Path(f).name.endswith(".env.example"))]
    assert bad == []


def test_no_binance_key_value_committed():
    # Biến khóa trong file đã commit chỉ được để trống hoặc là chỗ giữ chỗ rõ ràng.
    import re

    pat = re.compile(r"CT_BINANCE_API_(?:KEY|SECRET)\s*[=:]\s*['\"]?([A-Za-z0-9]{32,})")
    hits = []
    for f in _tracked_files():
        p = REPO_ROOT / f
        if p.suffix in {".png", ".ico", ".lock"} or not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        hits += [f for _ in pat.finditer(text)]
    assert hits == []
