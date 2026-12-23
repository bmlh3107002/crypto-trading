"""``ct-telegram``: cài và thử Telegram (NTF-03). Người dùng tự chạy trong container backend:

    ct-telegram chat-id   # tìm chat ID: gửi một mã ngẫu nhiên cho bot rồi lệnh này đọc lại
    ct-telegram test      # gửi một tin thử tới chat đã cấu hình

Chỗ duy nhất trong repo đọc tin nhắn từ Telegram, và chỉ để tìm mã nói trên: tin khác bị bỏ qua,
không in ra, không ghi lại. Không lệnh nào đổi trạng thái giao dịch hay đụng tới DB. Không bao giờ
in token hay thông điệp lỗi gốc (URL của Telegram chứa token).
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from crypto_trading.common.secrets import Secret, error_code_for_http
from crypto_trading.common.time import utcnow
from crypto_trading.config.telegram import CHAT_VAR, TOKEN_VAR, TelegramSetup, load_telegram
from crypto_trading.notify import texts
from crypto_trading.notify.telegram import BASE_URL, TelegramClient

WAIT = 180.0  # giây chờ người dùng gửi mã
POLL = 10  # giây Telegram giữ request khi chưa có tin
S = TelegramSetup

SETUP = {
    S.OFF: f"Chưa điền {TOKEN_VAR} và {CHAT_VAR} trong .env.",
    S.NO_TOKEN: f"Chưa điền {TOKEN_VAR} trong .env.",
    S.NO_CHAT_ID: f"Chưa điền {CHAT_VAR} trong .env. Lấy bằng lệnh: ct-telegram chat-id",
    S.BAD_TOKEN: f"{TOKEN_VAR} sai định dạng. Chép lại nguyên dòng @BotFather đưa, không thêm dấu "
                 "cách hay dấu nháy.",
    S.BAD_CHAT_ID: f"{CHAT_VAR} sai: phải là số dương của chat riêng, không phải nhóm hay kênh.",
}
ERRORS = {
    "AUTH_FAILED": "Telegram không nhận token này. Chép lại token từ @BotFather.",
    "FORBIDDEN": "Bot chưa được phép nhắn cho bạn: mở bot trong Telegram và bấm Start.",
    "CHAT_NOT_FOUND": f"Không có chat này. Lấy lại {CHAT_VAR} bằng lệnh: ct-telegram chat-id",
    "RATE_LIMITED": "Telegram bảo chờ. Đợi vài phút rồi thử lại.",
    "CONNECT_FAILED": "Không nối được tới api.telegram.org. Kiểm mạng hoặc tường lửa của máy này.",
    "TIMEOUT": "Telegram không trả lời kịp. Xem Telegram đã có tin chưa rồi hãy thử lại.",
    "HTTP_409": "Bot này đang được chương trình khác dùng. Tạo bot mới riêng cho dự án này.",
}


def _say(text: str) -> None:
    print(text, flush=True)  # ``docker exec`` không có ``-t``: không đẩy ngay thì mã hiện quá muộn


class CallError(Exception):
    """Mang mã ngắn, không mang thông điệp gốc."""


def _call(http: httpx.Client, base: str, token: Secret, method: str, body: dict) -> Any:
    try:
        r = http.post(f"{base}/bot{token.reveal()}/{method}", json=body)
        data = r.json() if r.status_code == 200 else None
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise CallError("CONNECT_FAILED") from None
    except httpx.TimeoutException:
        raise CallError("TIMEOUT") from None
    except (httpx.HTTPError, ValueError, OSError) as e:
        raise CallError(type(e).__name__) from None
    if r.status_code != 200:
        raise CallError("AUTH_FAILED" if r.status_code == 404
                        else error_code_for_http(r.status_code))
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise CallError("BAD_RESPONSE")
    return data.get("result")


def _find(updates: Any, code: str) -> tuple[int | None, str | None, int | None]:
    """(chat ID, loại chat, mã update cuối) của tin có đúng nội dung ``code``."""
    last = None
    for u in updates if isinstance(updates, list) else []:
        if not isinstance(u, dict) or not isinstance(u.get("update_id"), int):
            continue
        last = u["update_id"]
        m = u.get("message")
        chat = m.get("chat") if isinstance(m, dict) else None
        if isinstance(chat, dict) and isinstance(chat.get("id"), int) \
                and str(m.get("text", "")).strip() == code:
            return chat["id"], chat.get("type"), last
    return None, None, last


def chat_id(token: Secret, *, base_url: str = BASE_URL, wait: float = WAIT, poll: int = POLL,
            code: str | None = None, say: Callable[[str], None] = _say) -> int:
    code = code or f"{secrets.randbelow(900_000) + 100_000}"
    with httpx.Client(timeout=httpx.Timeout(poll + 10.0, connect=5.0),
                      follow_redirects=False) as http:
        me = _call(http, base_url, token, "getMe", {})
        name = me.get("username") if isinstance(me, dict) else None
        say(f"Token đúng. Bot của bạn: @{name}")
        say(f"Mở https://t.me/{name}, bấm Start, rồi gửi cho bot đúng mã này: {code}")
        say(f"Đang chờ, tối đa {wait / 60:.0f} phút...")
        end, offset = time.monotonic() + wait, None
        while time.monotonic() < end:
            body: dict[str, Any] = {"timeout": poll, "allowed_updates": ["message"]}
            if offset is not None:
                body["offset"] = offset
            found, kind, last = _find(_call(http, base_url, token, "getUpdates", body), code)
            offset = last + 1 if last is not None else offset
            if found is None:
                continue
            if kind != "private" or found <= 0:
                say("Mã được gửi trong nhóm hoặc kênh, người khác đọc được tin của bot. "
                    "Gửi lại mã trong chat riêng với bot.")
                continue
            say(f"Đã thấy. Ghi dòng này vào .env rồi chạy docker compose up -d:\n"
                f"{CHAT_VAR}={found}")
            return 0
    say("Hết giờ mà chưa thấy mã. Chạy lại lệnh và gửi mã mới.")
    return 1


def send_test(env: Mapping[str, str], token: Secret, chat: Secret, *, base_url: str = BASE_URL,
              say: Callable[[str], None] = _say) -> int:
    client = TelegramClient(token, chat, base_url=base_url)
    try:
        got = client.send(texts.message(
            texts.TEST, "TIN THỬ", env.get("CT_BINANCE_ENV") or "không rõ môi trường", utcnow(),
            ["Bot gửi được tin tới bạn.", "Đây là tin thử, không phải cảnh báo."]))
    finally:
        client.close()
    if got.ok:
        say("Telegram đã nhận tin thử. Xem điện thoại của bạn.")
        return 0
    say(f"Không gửi được ({got.error}). {ERRORS.get(got.error, 'Thử lại sau ít phút.')}")
    return 1


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None,
         base_url: str = BASE_URL) -> int:
    p = argparse.ArgumentParser(prog="ct-telegram", description="Cài và thử cảnh báo Telegram")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("chat-id", help="Tìm chat ID của bạn")
    sub.add_parser("test", help="Gửi một tin thử")
    cmd = p.parse_args(argv).cmd
    env = os.environ if env is None else env
    cfg = load_telegram(env)
    if cfg.token is None or (cmd == "test" and cfg.setup is not S.READY):
        print(SETUP[cfg.setup], file=sys.stderr)
        return 2
    try:
        if cmd == "chat-id":
            return chat_id(cfg.token, base_url=base_url)
        return send_test(env, cfg.token, cfg.chat_id, base_url=base_url)
    except CallError as e:
        code = str(e)
        print(f"LỖI {code}. {ERRORS.get(code, 'Thử lại sau ít phút.')}", file=sys.stderr)
    except KeyboardInterrupt:
        print("Đã dừng.", file=sys.stderr)
    except Exception as e:  # noqa: BLE001 — vết lỗi có thể chứa URL kèm token
        print(f"LỖI {type(e).__name__}", file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
