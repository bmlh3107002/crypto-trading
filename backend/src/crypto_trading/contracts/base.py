"""Lớp gốc cho mọi data contract (CORE-01).

Nguồn: gold_trading@72b7dd2 ``backend/src/gold_trading/contracts/base.py`` + bản vá ``model_copy``
của ``contracts/market_view.py`` đưa lên lớp gốc (khuyến nghị KN-21, phát hiện F-10 của bản đánh giá
``docs/danh-gia/danh-gia-GD0-GD4.md`` bên bot vàng).

Bất biến:
- ``frozen``: không sửa được sau khi tạo.
- ``extra="forbid"``: trường lạ (gõ sai tên, dữ liệu thừa từ API) bị từ chối, không lặng lẽ bỏ qua.
- ``allow_inf_nan=False``: NaN / ±Infinity không bao giờ là giá, khối lượng hay số tiền hợp lệ.
- ``validate_default=True``: giá trị mặc định cũng đi qua kiểm tra.
- ``model_copy`` luôn kiểm tra lại; ``model_construct`` và ``copy`` (tạo không kiểm tra) bị cấm.
- Instance truyền lại vào ``model_validate`` / trường lồng nhau luôn được kiểm tra lại.

Giới hạn còn lại (Python không chặn được): ``object.__setattr__(contract, ...)`` vẫn sửa được một
instance tại chỗ. Code dự án **không bao giờ** dùng cách này; instance bị sửa như vậy sẽ bị từ chối
ở lần ``model_copy`` / ``model_validate`` / lồng vào contract khác tiếp theo.
"""

from __future__ import annotations

from typing import Any, NoReturn, Self

from pydantic import BaseModel, ConfigDict


class Contract(BaseModel):
    """Base cho mọi contract: bất biến, không nhận trường lạ, không có đường tạo bỏ qua kiểm tra."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
        validate_default=True,
        # Truyền một instance có sẵn vào model_validate / làm trường lồng nhau → kiểm tra lại,
        # không tin instance (có thể đã bị sửa bằng object.__setattr__).
        revalidate_instances="always",
    )

    def model_copy(self, *, update: dict[str, Any] | None = None, deep: bool = False) -> Self:
        """``model_copy`` mặc định của Pydantic **không** kiểm tra lại ``update`` → có thể lén tạo
        bản ghi sai (vd. SL sai chiều, gỡ cờ chất lượng). Ở đây luôn dựng lại qua kiểm tra.

        ``deep`` được giữ cho tương thích chữ ký; bản dựng lại luôn là bản mới hoàn toàn.
        """
        data = self.model_dump()
        data.update(update or {})
        return type(self).model_validate(data)

    def copy(self, *args: Any, **kwargs: Any) -> NoReturn:  # type: ignore[override]
        """``BaseModel.copy`` (API cũ của Pydantic v1, vẫn còn ở v2) nhận ``update`` mà **không**
        kiểm tra → cấm hẳn. Dùng ``model_copy``."""
        raise TypeError(f"{type(self).__name__}.copy bị cấm: dùng model_copy (CORE-01)")

    @classmethod
    def model_construct(cls, _fields_set: set[str] | None = None, **values: Any) -> NoReturn:
        """Cấm tạo contract mà không kiểm tra. Dùng ``model_validate`` hoặc gọi hàm khởi tạo."""
        raise TypeError(
            f"{cls.__name__}.model_construct bị cấm: contract phải đi qua kiểm tra (CORE-01)"
        )
