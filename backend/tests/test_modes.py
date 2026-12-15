"""MOD-01, MOD-02: Mode Manager — LIVE khóa mặc định, chặn SAMPLE (case 0-C21, 0-C22)."""

from __future__ import annotations

import pytest

from crypto_trading.common.enums import BinanceEnv, TradingMode
from crypto_trading.modes.manager import (
    LIVE_CHECKLIST,
    LIVE_CONFIRMATION,
    LiveGates,
    ModeChangeError,
    ModeManager,
)
from crypto_trading.storage.startup import apply_startup
from tests.conftest import T0

REPOS = ["sqlite_file_repo", "pg_repo"]

OPEN = LiveGates(live_unlocked=True, binance_env=BinanceEnv.MAINNET,
                 api_key_ok=lambda: True, data_is_sample=lambda: False)
FULL = {k: True for k in LIVE_CHECKLIST}
LIVE_OK = dict(reauthenticated=True, confirmation=LIVE_CONFIRMATION, checklist=FULL)


@pytest.fixture(params=REPOS)
def repo(request):
    return request.getfixturevalue(request.param)


def mm(repo, gates=OPEN) -> ModeManager:
    return ModeManager(repo, gates, clock=lambda: T0)


def go(m, to, **kw):
    return m.set_mode(to, actor="user", reason_code="USER_REQUEST", **kw)


def test_default_paper(repo):
    assert mm(repo).mode is TradingMode.PAPER


def test_default_gates_block_everything_but_paper(repo):
    m = ModeManager(repo, clock=lambda: T0)
    with pytest.raises(ModeChangeError) as e:
        go(m, TradingMode.SHADOW)
    assert e.value.reason == "SAMPLE_DATA"
    with pytest.raises(ModeChangeError):
        go(m, TradingMode.LIVE, **LIVE_OK)
    assert m.mode is TradingMode.PAPER


def test_live_happy_path_then_back_to_paper(repo):
    m = mm(repo)
    c = go(m, TradingMode.LIVE, **LIVE_OK)
    assert (c.from_mode, c.to_mode) == ("PAPER", "LIVE") and m.mode is TradingMode.LIVE
    # Về PAPER luôn được phép, không cần điều kiện.
    go(m, TradingMode.PAPER)
    assert m.mode is TradingMode.PAPER


@pytest.mark.parametrize("gates,kw,reason", [
    (LiveGates(live_unlocked=False, binance_env=BinanceEnv.MAINNET, api_key_ok=lambda: True,
               data_is_sample=lambda: False), LIVE_OK, "LIVE_LOCKED"),
    (LiveGates(live_unlocked=True, binance_env=BinanceEnv.TESTNET, api_key_ok=lambda: True,
               data_is_sample=lambda: False), LIVE_OK, "NOT_MAINNET"),
    (LiveGates(live_unlocked=True, binance_env=BinanceEnv.MAINNET, api_key_ok=lambda: False,
               data_is_sample=lambda: False), LIVE_OK, "API_KEY_CHECK_FAILED"),
    (LiveGates(live_unlocked=True, binance_env=BinanceEnv.MAINNET, api_key_ok=lambda: 1 / 0,
               data_is_sample=lambda: False), LIVE_OK, "API_KEY_CHECK_FAILED"),
    (LiveGates(live_unlocked=True, binance_env=BinanceEnv.MAINNET, api_key_ok=lambda: "yes",
               data_is_sample=lambda: False), LIVE_OK, "API_KEY_CHECK_FAILED"),
    (OPEN, {**LIVE_OK, "reauthenticated": False}, "REAUTH_REQUIRED"),
    (OPEN, {**LIVE_OK, "reauthenticated": "true"}, "REAUTH_REQUIRED"),
    (OPEN, {**LIVE_OK, "confirmation": None}, "CONFIRMATION_MISMATCH"),
    (OPEN, {**LIVE_OK, "confirmation": LIVE_CONFIRMATION.lower()}, "CONFIRMATION_MISMATCH"),
    (OPEN, {**LIVE_OK, "confirmation": LIVE_CONFIRMATION + " "}, "CONFIRMATION_MISMATCH"),
    (OPEN, {**LIVE_OK, "checklist": {}}, "CHECKLIST_INCOMPLETE"),
    (OPEN, {**LIVE_OK, "checklist": {**FULL, "kill_switch_tested": False}},
     "CHECKLIST_INCOMPLETE"),
    (OPEN, {**LIVE_OK, "checklist": {**FULL, "exchange_stop_loss_tested": "yes"}},
     "CHECKLIST_INCOMPLETE"),
])
def test_live_rejections_are_audited(repo, gates, kw, reason):
    # 0-C22
    m = mm(repo, gates)
    with pytest.raises(ModeChangeError) as e:
        go(m, TradingMode.LIVE, **kw)
    assert e.value.reason == reason
    assert m.mode is TradingMode.PAPER
    a = repo.audit()[0]
    assert (a.action, a.outcome) == ("mode.change", "REJECTED")
    assert a.payload == {"from": "PAPER", "to": "LIVE", "reason": reason}


@pytest.mark.parametrize("sample", [lambda: True, lambda: 1 / 0, lambda: None, lambda: "no"])
@pytest.mark.parametrize("to", [TradingMode.SHADOW, TradingMode.LIVE])
def test_sample_or_unknown_data_blocks_shadow_and_live(repo, sample, to):
    # 0-C21: SAMPLE hoặc không xác định được → chặn.
    gates = LiveGates(live_unlocked=True, binance_env=BinanceEnv.MAINNET,
                      api_key_ok=lambda: True, data_is_sample=sample)
    with pytest.raises(ModeChangeError) as e:
        go(mm(repo, gates), to, **LIVE_OK)
    assert e.value.reason == "SAMPLE_DATA"


def test_shadow_allowed_with_real_data_without_live_gates(repo):
    gates = LiveGates(data_is_sample=lambda: False)  # TESTNET, LIVE khóa
    m = mm(repo, gates)
    go(m, TradingMode.SHADOW)
    assert m.mode is TradingMode.SHADOW


def test_backtest_not_reachable(repo):
    with pytest.raises(ModeChangeError) as e:
        go(mm(repo), TradingMode.BACKTEST)
    assert e.value.reason == "BACKTEST_NOT_A_SERVICE_MODE"


@pytest.mark.parametrize("bad", ["live", " LIVE", "TURBO"])
def test_unknown_target_rejected_before_anything(repo, bad):
    with pytest.raises(ValueError):
        go(mm(repo), bad)
    assert repo.audit() == [] and mm(repo).mode is TradingMode.PAPER


def test_same_mode_is_noop(repo):
    assert go(mm(repo), TradingMode.PAPER) is None
    assert repo.last_mode_change() is None


def test_write_failure_keeps_mode(repo, monkeypatch):
    m = mm(repo)

    def boom(_):
        raise RuntimeError("DB ghi lỗi")

    monkeypatch.setattr(repo, "append_mode", boom)
    with pytest.raises(RuntimeError):
        go(m, TradingMode.LIVE, **LIVE_OK)
    monkeypatch.undo()
    assert m.mode is TradingMode.PAPER


def test_audit_failure_does_not_turn_rejection_into_success(repo, monkeypatch):
    def boom(_):
        raise RuntimeError("audit lỗi")

    monkeypatch.setattr(repo, "append_audit", boom)
    with pytest.raises(ModeChangeError):
        go(mm(repo, LiveGates()), TradingMode.LIVE, **LIVE_OK)
    monkeypatch.undo()
    assert mm(repo).mode is TradingMode.PAPER


def test_live_relocked_to_paper_after_restart(repo):
    go(mm(repo), TradingMode.LIVE, **LIVE_OK)
    apply_startup(repo, clock=lambda: T0)
    assert mm(repo).mode is TradingMode.PAPER


def test_checklist_items():
    assert "exchange_stop_loss_tested" in LIVE_CHECKLIST
    assert "guardian_ea_tested" not in LIVE_CHECKLIST
