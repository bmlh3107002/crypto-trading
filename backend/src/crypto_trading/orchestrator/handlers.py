"""Danh sách bộ xử lý job. Backend và lệnh chạy lại (``ct-replay``) dùng **chung** danh sách này."""

from __future__ import annotations

from crypto_trading.analysts.event import event_handler
from crypto_trading.analysts.positioning import positioning_handler
from crypto_trading.analysts.regime import regime_handler
from crypto_trading.analysts.technical import technical_handler
from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.metrics import MetricStore
from crypto_trading.storage.official import CalendarStore, CheckStore
from crypto_trading.storage.repository import SqlRepository


def build_handlers(repo: SqlRepository) -> tuple[Handler, ...]:
    candles = CandleStore(repo)
    return (technical_handler(candles), regime_handler(candles),
            event_handler(CalendarStore(repo), CheckStore(repo)),
            positioning_handler(MetricStore(repo)))
