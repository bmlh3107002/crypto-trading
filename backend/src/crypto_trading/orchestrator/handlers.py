"""Danh sách bộ xử lý job. Backend và lệnh chạy lại (``ct-replay``) dùng **chung** danh sách này."""

from __future__ import annotations

from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.storage.repository import SqlRepository


def build_handlers(repo: SqlRepository) -> tuple[Handler, ...]:
    return ()  # bản phân tích đầu tiên tới ở GĐ3
