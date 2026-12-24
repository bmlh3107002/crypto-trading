"""Danh sách bộ xử lý job. Backend và lệnh chạy lại (``ct-replay``) dùng **chung** danh sách này."""

from __future__ import annotations

from crypto_trading.analysts.event import TRIGGER, event_handler
from crypto_trading.analysts.news import news_handler
from crypto_trading.analysts.positioning import positioning_handler
from crypto_trading.analysts.regime import regime_handler
from crypto_trading.analysts.technical import technical_handler
from crypto_trading.orchestrator.jobs import Handler
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.metrics import MetricStore
from crypto_trading.storage.official import CalendarStore, CheckStore, NewsStore
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.strategy import day_range, reversal
from crypto_trading.strategy.breakout import strategy_handler


def build_handlers(repo: SqlRepository) -> tuple[Handler, ...]:
    candles, calendar, checks = CandleStore(repo), CalendarStore(repo), CheckStore(repo)
    return (technical_handler(candles), regime_handler(candles), event_handler(calendar, checks),
            positioning_handler(MetricStore(repo)),
            news_handler(NewsStore(repo), calendar, checks, TRIGGER),
            strategy_handler(candles),
            strategy_handler(candles, reversal.STRATEGY, reversal.evaluate),
            strategy_handler(candles, day_range.STRATEGY, day_range.evaluate))
