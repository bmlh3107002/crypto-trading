"""CORE-03: enum chuẩn — đúng tập giá trị, không nhận giá trị "gần đúng"."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from crypto_trading.common.enums import (
    MODES_BLOCKED_ON_SAMPLE,
    AuditOutcome,
    BinanceEnv,
    LoginOutcome,
    SafetyState,
    SourceStatus,
    TradingMode,
)
from crypto_trading.contracts.base import Contract

EXPECTED = {
    SourceStatus: {"HEALTHY", "STALE", "MISSING", "INVALID"},
    SafetyState: {"ACTIVE", "PAUSED", "HALTED"},
    TradingMode: {"BACKTEST", "PAPER", "SHADOW", "LIVE"},
    BinanceEnv: {"TESTNET", "MAINNET"},
    AuditOutcome: {"ACCEPTED", "REJECTED", "NOOP"},
    LoginOutcome: {"SUCCESS", "FAILURE", "LOCKED_OUT"},
}


@pytest.mark.parametrize("enum_cls", list(EXPECTED))
def test_exact_member_set(enum_cls):
    # Thêm / bớt / đổi giá trị trạng thái an toàn phải là quyết định có chủ đích (sửa cả test này).
    assert {m.value for m in enum_cls} == EXPECTED[enum_cls]


@pytest.mark.parametrize("enum_cls", list(EXPECTED))
def test_value_equals_name_uppercase(enum_cls):
    for m in enum_cls:
        assert m.value == m.name == m.value.upper().strip()
        assert str(m) == m.value


def test_blocked_on_sample_is_shadow_and_live_only():
    assert MODES_BLOCKED_ON_SAMPLE == {TradingMode.SHADOW, TradingMode.LIVE}


class Cfg(Contract):
    env: BinanceEnv
    mode: TradingMode
    safety: SafetyState


def cfg(**kw):
    base = dict(env="TESTNET", mode="PAPER", safety="PAUSED")
    base.update(kw)
    return Cfg(**base)


def test_contract_accepts_exact_values():
    c = cfg(env="MAINNET", mode="LIVE", safety="ACTIVE")
    assert c.env is BinanceEnv.MAINNET and c.mode is TradingMode.LIVE
    assert c.safety is SafetyState.ACTIVE


@pytest.mark.parametrize(
    "field,bad",
    [
        ("env", "mainnet"), ("env", " MAINNET"), ("env", "MAINNET\n"), ("env", "PROD"),
        ("env", ""), ("env", None), ("env", 1),
        ("mode", "live"), ("mode", "Live"), ("mode", "LIVE "), ("mode", True),
        ("safety", "active"), ("safety", "RUNNING"),
    ],
)
def test_contract_rejects_near_miss_values(field, bad):
    with pytest.raises(ValidationError):
        cfg(**{field: bad})


def test_enum_lookup_rejects_near_miss():
    with pytest.raises(ValueError):
        BinanceEnv("mainnet")
    with pytest.raises(ValueError):
        TradingMode(" LIVE")


def test_json_roundtrip():
    c = cfg(env="MAINNET", mode="SHADOW")
    assert Cfg.model_validate_json(c.model_dump_json()) == c
    assert c.model_dump(mode="json")["env"] == "MAINNET"
