"""Cấu hình Telegram (NTF-01, case 8-C01).

Khác khóa Binance: thiếu hoặc sai **không** làm backend dừng. Chỉ phần gửi tin không chạy, và
Dashboard nói rõ vì sao. Không bao giờ ném lỗi, không bao giờ nhắc lại giá trị đã đọc.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum, unique

from crypto_trading.common.secrets import Secret
from crypto_trading.ops.logging import register_secret

TOKEN_VAR, CHAT_VAR = "CT_TELEGRAM_BOT_TOKEN", "CT_TELEGRAM_CHAT_ID"
_TOKEN = re.compile(r"[0-9]{6,12}:[A-Za-z0-9_-]{30,64}")
#: Chỉ chat riêng (số dương). ID nhóm và kênh là số âm hoặc ``@tên``: người khác đọc được tin.
_CHAT = re.compile(r"[1-9][0-9]{4,15}")


@unique
class TelegramSetup(StrEnum):
    OFF = "OFF"  # chưa điền gì
    NO_TOKEN = "NO_TOKEN"
    NO_CHAT_ID = "NO_CHAT_ID"
    BAD_TOKEN = "BAD_TOKEN"
    BAD_CHAT_ID = "BAD_CHAT_ID"
    READY = "READY"


@dataclass(frozen=True)
class TelegramConfig:
    """``token`` / ``chat_id`` có thể thiếu; chỉ ``READY`` mới gửi được."""
    setup: TelegramSetup
    token: Secret | None = None
    chat_id: Secret | None = None


def _read(env: Mapping[str, str], var: str, shape: re.Pattern[str]) -> tuple[str, bool]:
    raw = (env.get(var) or "").strip()
    if len(raw) >= 8:
        register_secret(raw)  # sai định dạng vẫn có thể là token thật dán lẫn ký tự thừa
    return raw, shape.fullmatch(raw) is not None


def load_telegram(env: Mapping[str, str]) -> TelegramConfig:
    S = TelegramSetup
    token, token_ok = _read(env, TOKEN_VAR, _TOKEN)
    chat, chat_ok = _read(env, CHAT_VAR, _CHAT)
    secret = Secret("telegram_bot_token", token) if token_ok else None
    if not token:
        return TelegramConfig(S.NO_TOKEN if chat else S.OFF)
    if secret is None:
        return TelegramConfig(S.BAD_TOKEN)
    if not chat:
        return TelegramConfig(S.NO_CHAT_ID, secret)
    if not chat_ok:
        return TelegramConfig(S.BAD_CHAT_ID, secret)
    # ``Secret`` cần ≥ 8 ký tự để che log an toàn; ID ngắn hơn thì thêm số 0 ở đầu (cùng giá trị).
    return TelegramConfig(S.READY, secret, Secret("telegram_chat_id", chat.rjust(8, "0")))
