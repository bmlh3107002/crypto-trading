"""CORE-01: lớp gốc ``Contract`` — kể cả các đường lén tạo bản ghi sai."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError, model_validator

from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract

T0 = datetime(2026, 12, 15, 1, 0, tzinfo=UTC)


class Leg(Contract):
    """Contract mẫu chỉ dùng trong test: lệnh mua phải có SL < giá vào."""

    entry: Decimal
    stop_loss: Decimal
    size: float
    at: UtcDatetime
    tags: frozenset[str] = frozenset()

    @model_validator(mode="after")
    def _stop_below_entry(self) -> Leg:
        if self.stop_loss >= self.entry:
            raise ValueError("SL phải thấp hơn giá vào")
        return self


class Wrapper(Contract):
    leg: Leg
    note: str


def leg(**kw) -> Leg:
    base = dict(entry=Decimal("100000.0"), stop_loss=Decimal("99000.0"), size=0.01, at=T0)
    base.update(kw)
    return Leg(**base)


# --- thời gian ---------------------------------------------------------------------------


def test_naive_datetime_rejected():
    with pytest.raises(ValidationError, match="timezone"):
        leg(at=datetime(2026, 12, 15, 1, 0))


def test_other_timezone_normalized_to_utc():
    hcm = timezone(timedelta(hours=7))
    x = leg(at=datetime(2026, 12, 15, 8, 0, tzinfo=hcm))
    assert x.at == T0
    assert x.at.utcoffset() == timedelta(0)


def test_iso_string_with_offset_parsed_to_utc():
    assert leg(at="2026-12-15T08:00:00+07:00").at == T0


def test_iso_string_without_offset_rejected():
    with pytest.raises(ValidationError, match="timezone"):
        leg(at="2026-12-15T01:00:00")


# --- bất biến / trường lạ ----------------------------------------------------------------


def test_extra_field_rejected():
    with pytest.raises(ValidationError, match="extra"):
        leg(leverage=30)


def test_frozen_assignment_rejected():
    x = leg()
    with pytest.raises(ValidationError):
        x.size = 1.0  # type: ignore[misc]


def test_frozen_contract_is_hashable_and_equal_by_value():
    assert leg() == leg()
    assert hash(leg()) == hash(leg())


# --- số không hợp lệ ---------------------------------------------------------------------


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), "NaN", "Infinity"])
def test_float_nan_inf_rejected(bad):
    with pytest.raises(ValidationError):
        leg(size=bad)


@pytest.mark.parametrize(
    "bad", [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), "NaN", "-Inf"]
)
def test_decimal_nan_inf_rejected(bad):
    with pytest.raises(ValidationError):
        leg(entry=bad)


# --- model_copy luôn kiểm tra lại --------------------------------------------------------


def test_model_copy_rejects_update_breaking_cross_field_rule():
    # Pydantic mặc định cho qua → SL nằm trên giá vào của lệnh mua mà không ai biết.
    with pytest.raises(ValidationError, match="SL phải thấp hơn"):
        leg().model_copy(update={"stop_loss": Decimal("101000")})


def test_model_copy_rejects_unknown_field():
    with pytest.raises(ValidationError, match="extra"):
        leg().model_copy(update={"leverage": 30})


@pytest.mark.parametrize("update", [{"size": float("nan")}, {"at": datetime(2026, 1, 1)}])
def test_model_copy_rejects_invalid_values(update):
    with pytest.raises(ValidationError):
        leg().model_copy(update=update)


def test_model_copy_valid_update_returns_new_validated_instance():
    hcm = timezone(timedelta(hours=7))
    orig = leg()
    new = orig.model_copy(update={"size": 0.02, "at": datetime(2026, 12, 15, 9, 0, tzinfo=hcm)})
    assert type(new) is Leg
    assert new.size == 0.02
    assert new.at == T0 + timedelta(hours=1)
    assert new.at.tzinfo is UTC
    assert orig.size == 0.01  # bản gốc không đổi


def test_model_copy_without_update_equals_original():
    x = leg(tags=frozenset({"A", "B"}))
    y = x.model_copy()
    assert y == x and y is not x
    assert isinstance(y.tags, frozenset)


def test_model_copy_deep_also_validates():
    with pytest.raises(ValidationError):
        leg().model_copy(update={"stop_loss": Decimal("200000")}, deep=True)


def test_model_copy_revalidates_nested_contract_given_as_dict():
    w = Wrapper(leg=leg(), note="x")
    bad = leg().model_dump() | {"stop_loss": Decimal("200000")}
    with pytest.raises(ValidationError, match="SL phải thấp hơn"):
        w.model_copy(update={"leg": bad})


def test_model_copy_keeps_decimal_exact():
    x = leg(entry=Decimal("104321.12345678"))
    assert x.model_copy().entry == Decimal("104321.12345678")


# --- không có đường tạo bỏ qua kiểm tra --------------------------------------------------


def test_model_construct_forbidden():
    with pytest.raises(TypeError, match="model_construct"):
        Leg.model_construct(entry=Decimal("1"), stop_loss=Decimal("2"), size=0.01, at=T0)


def test_model_construct_forbidden_on_nested_and_base():
    with pytest.raises(TypeError):
        Wrapper.model_construct()
    with pytest.raises(TypeError):
        Contract.model_construct()


def test_invalid_default_is_validated():
    class Bad(Contract):
        size: float = float("nan")

    with pytest.raises(ValidationError):
        Bad()


# --- sao chép / tuần tự hóa --------------------------------------------------------------


def test_copy_and_deepcopy_keep_valid_equal_object():
    x = Wrapper(leg=leg(), note="n")
    assert copy.copy(x) == x
    assert copy.deepcopy(x) == x


def test_json_roundtrip_exact():
    x = leg(entry=Decimal("104321.12345678"), tags=frozenset({"A"}))
    raw = x.model_dump_json()
    json.loads(raw)  # JSON hợp lệ
    assert Leg.model_validate_json(raw) == x


def test_json_input_rejects_extra_and_naive_time():
    raw = leg().model_dump(mode="json")
    with pytest.raises(ValidationError):
        Leg.model_validate_json(json.dumps(raw | {"x": 1}))
    with pytest.raises(ValidationError):
        Leg.model_validate_json(json.dumps(raw | {"at": "2026-12-15T01:00:00"}))


def test_legacy_copy_forbidden():
    # Soát CORE-01: BaseModel.copy(update=...) của Pydantic v1 vẫn còn và KHÔNG kiểm tra.
    with pytest.raises(TypeError, match="copy"):
        leg().copy(update={"stop_loss": Decimal("200000")})


def test_tampered_instance_rejected_when_revalidated_or_nested():
    # object.__setattr__ lách được frozen (giới hạn của Python) → mọi lần dùng lại phải bắt được.
    x = leg()
    object.__setattr__(x, "stop_loss", Decimal("200000"))
    with pytest.raises(ValidationError, match="SL phải thấp hơn"):
        Leg.model_validate(x)
    with pytest.raises(ValidationError, match="SL phải thấp hơn"):
        Wrapper(leg=x, note="n")
    with pytest.raises(ValidationError, match="SL phải thấp hơn"):
        x.model_copy()


def test_numeric_string_accepted_for_decimal():
    # Binance trả giá/khối lượng dạng chuỗi → Decimal giữ chính xác, không qua float.
    assert leg(entry="104321.10000001").entry == Decimal("104321.10000001")


def test_tampered_field_value_rejected_when_revalidated_or_nested():
    # Sai ở mức một trường (không qua luật chéo trường) chỉ bị bắt nhờ revalidate_instances.
    x = leg()
    object.__setattr__(x, "size", float("nan"))
    with pytest.raises(ValidationError):
        Leg.model_validate(x)
    with pytest.raises(ValidationError):
        Wrapper(leg=x, note="n")
