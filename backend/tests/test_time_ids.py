"""CORE-04: tiện ích thời gian (gồm mốc mili-giây Binance) và ID."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone

import pytest

from crypto_trading.common.ids import new_id
from crypto_trading.common.time import (
    EPOCH,
    ensure_utc,
    floor_epoch_ms,
    from_epoch_ms,
    to_epoch_ms,
    utcnow,
)

# Giá trị tham chiếu tính tay / công khai:
# - 2017-07-03T00:00:00Z = 1499040000000 (openTime mẫu trong tài liệu kline của Binance)
# - 2020-01-01T00:00:00Z = 1577836800000, 2024-01-01T00:00:00Z = 1704067200000 (Unix time chuẩn)
REFERENCE = [
    (0, datetime(1970, 1, 1, tzinfo=UTC)),
    (1499040000000, datetime(2017, 7, 3, tzinfo=UTC)),
    (1577836800000, datetime(2020, 1, 1, tzinfo=UTC)),
    (1704067200000, datetime(2024, 1, 1, tzinfo=UTC)),
    (1704067200123, datetime(2024, 1, 1, 0, 0, 0, 123000, tzinfo=UTC)),
    # closeTime của nến H1 theo quy ước Binance = openTime + 1 giờ − 1 ms
    (1704070799999, datetime(2024, 1, 1, 0, 59, 59, 999000, tzinfo=UTC)),
]


# --- utcnow / ensure_utc ------------------------------------------------------------------


def test_utcnow_is_aware_utc():
    now = utcnow()
    assert now.tzinfo is UTC and now.utcoffset() == timedelta(0)


def test_ensure_utc_converts_other_timezone():
    hcm = timezone(timedelta(hours=7))
    got = ensure_utc(datetime(2026, 12, 15, 8, tzinfo=hcm))
    assert got == datetime(2026, 12, 15, 1, tzinfo=UTC)
    assert ensure_utc(datetime(2026, 12, 15, 8, tzinfo=hcm)).tzinfo is UTC


def test_ensure_utc_rejects_naive_and_non_datetime():
    with pytest.raises(ValueError, match="timezone"):
        ensure_utc(datetime(2026, 12, 15))
    with pytest.raises(TypeError):
        ensure_utc("2026-12-15T00:00:00Z")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ensure_utc(1704067200000)  # type: ignore[arg-type]


# --- mốc mili-giây Binance -----------------------------------------------------------------


@pytest.mark.parametrize("ms,dt", REFERENCE)
def test_from_epoch_ms_reference(ms, dt):
    got = from_epoch_ms(ms)
    assert got == dt and got.tzinfo is UTC


@pytest.mark.parametrize("ms,dt", REFERENCE)
def test_to_epoch_ms_reference(ms, dt):
    assert to_epoch_ms(dt) == ms


@pytest.mark.parametrize("ms,_", REFERENCE)
def test_roundtrip_exact(ms, _):
    assert to_epoch_ms(from_epoch_ms(ms)) == ms


def test_roundtrip_exact_over_many_13_digit_values():
    # Hàm dùng số nguyên → khứ hồi luôn chính xác tới mili-giây.
    base = 1704067200000
    for k in range(0, 5_000_000, 997):
        ms = base + k * 1_000_003 + (k % 1000)
        assert to_epoch_ms(from_epoch_ms(ms)) == ms


def test_to_epoch_ms_other_timezone():
    hcm = timezone(timedelta(hours=7))
    assert to_epoch_ms(datetime(2024, 1, 1, 7, tzinfo=hcm)) == 1704067200000


@pytest.mark.parametrize("bad", [True, False, 1.0, 1704067200000.0, "1704067200000", None])
def test_from_epoch_ms_rejects_non_int(bad):
    with pytest.raises(TypeError):
        from_epoch_ms(bad)


def test_from_epoch_ms_rejects_negative():
    with pytest.raises(ValueError, match="âm"):
        from_epoch_ms(-1)


def test_from_epoch_ms_rejects_overflow_with_value_error():
    assert from_epoch_ms(253402300799999).year == 9999
    with pytest.raises(ValueError, match="9999"):
        from_epoch_ms(253402300800000)
    with pytest.raises(ValueError, match="9999"):
        from_epoch_ms(10**30)


def test_to_epoch_ms_rejects_sub_millisecond():
    with pytest.raises(ValueError, match="floor_epoch_ms"):
        to_epoch_ms(datetime(2024, 1, 1, 0, 0, 0, 123456, tzinfo=UTC))


def test_to_epoch_ms_rejects_naive():
    with pytest.raises(ValueError, match="timezone"):
        to_epoch_ms(datetime(2024, 1, 1))


def test_floor_epoch_ms_rounds_down():
    assert floor_epoch_ms(datetime(2024, 1, 1, 0, 0, 0, 123999, tzinfo=UTC)) == 1704067200123
    assert floor_epoch_ms(datetime(2024, 1, 1, 0, 0, 0, 999, tzinfo=UTC)) == 1704067200000


def test_floor_epoch_ms_rejects_before_epoch_and_naive():
    with pytest.raises(ValueError, match="trước epoch"):
        floor_epoch_ms(EPOCH - timedelta(milliseconds=1))
    with pytest.raises(ValueError, match="timezone"):
        floor_epoch_ms(datetime(2024, 1, 1))


# --- ID ------------------------------------------------------------------------------------


def test_new_id_format_and_unique():
    ids = {new_id("st") for _ in range(10_000)}
    assert len(ids) == 10_000
    assert all(re.fullmatch(r"st_[0-9a-f]{32}", i) for i in ids)


@pytest.mark.parametrize(
    "bad", ["", "ST", "s t", "st_", "1st", "a" * 17, "st\n", "đ", None, 1]
)
def test_new_id_rejects_bad_prefix(bad):
    with pytest.raises(ValueError, match="tiền tố"):
        new_id(bad)  # type: ignore[arg-type]


def test_new_id_accepts_boundary_prefixes():
    assert new_id("a").startswith("a_")
    assert new_id("a" * 16).startswith("a" * 16 + "_")
