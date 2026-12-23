"""Lời văn của tin Telegram (NTF-02). Hàm thuần: nhận số liệu, trả chữ. Mẫu tin ở
``docs/thiet-ke/14-thong-bao-telegram.md``.

Dòng đầu là tiêu đề kèm môi trường, dòng hai là giờ VN. Không có lời khuyên mua bán; thiếu số nào
thì nói là thiếu."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import groupby
from typing import Any

from crypto_trading.common.enums import BinanceEnv, SafetyState
from crypto_trading.contracts.symbol_rules import PERPETUAL_END, SymbolRules
from crypto_trading.notify.notice import VN
from crypto_trading.storage.alerts import SafetyRow
from crypto_trading.storage.official import CalendarRow

BAD, WARN, GOOD, INFO = "🔴", "🟡", "🟢", "⚪"


def number(v: Decimal | float | int) -> str:
    """1546.230 → ``1.546,23``."""
    d = v if isinstance(v, Decimal) else Decimal(str(v))
    return f"{d.normalize():,f}".translate(str.maketrans(",.", ".,"))


def coin(symbol: str) -> str:
    return symbol.removesuffix("USDT")


def coins(symbols: Iterable[str]) -> str:
    return ", ".join(coin(s) for s in symbols)


def clock(at: datetime, now: datetime) -> str:
    """Giờ VN; khác ngày với ``now`` thì ghi cả ngày."""
    a, n = at.astimezone(VN), now.astimezone(VN)
    if a.date() == n.date():
        return f"{a:%H:%M}"
    return f"{a:%H:%M %d/%m}" if a.year == n.year else f"{a:%H:%M %d/%m/%Y}"


def span(d: timedelta) -> str:
    m = max(int(d.total_seconds()) // 60, 0)
    if m < 1:
        return "chưa tới 1 phút"
    days, rest = divmod(m, 1440)
    h, m = divmod(rest, 60)
    if days:
        return f"{days} ngày {h} giờ" if h else f"{days} ngày"
    return (f"{h} giờ {m} phút" if m else f"{h} giờ") if h else f"{m} phút"


def message(mark: str, title: str, env: str, at: datetime, lines: Sequence[str],
            about: str = "") -> str:
    head = f"{at.astimezone(VN):%H:%M %d/%m} (giờ VN)" + (f" · {about}" if about else "")
    return "\n".join([f"{mark} {title} · {env}", head, *lines])


# --- Safety --------------------------------------------------------------------------------------

REASON = {
    "KILL_SWITCH": "bấm HALT trên Dashboard",
    "USER_PAUSE": "bấm Tạm dừng trên Dashboard",
    "USER_RESUME": "bấm Mở lại trên Dashboard",
    "IP_BANNED": "Binance cấm IP (418)",
    "API_KEY_UNSAFE": "khóa API sai quyền",
    "STARTUP_REQUIRES_REVIEW": "backend vừa khởi động lại, cần bạn xem rồi mở lại",
}
WHO = {"user": "bạn, trên Dashboard", "system": "bot tự làm",
       "break-glass": "lệnh ct-break-glass trên máy chủ"}


def reason(code: str) -> str:
    if code.startswith("BREAK_GLASS"):
        note = code.removeprefix("BREAK_GLASS").strip("_")
        return "dừng khẩn bằng ct-break-glass" + (f" ({note})" if note else "")
    return REASON.get(code, code)


def safety(row: SafetyRow, env: str) -> str:
    c = row.change
    who = WHO.get(c.actor, c.actor)
    if c.to_state is SafetyState.HALTED:
        return message(BAD, "DỪNG KHẨN (HALTED)", env, c.at, [
            f"Lý do: {reason(c.reason_code)}.", f"Người dừng: {who}.",
            "Bot không mở lệnh mới. Chỉ mở lại được trên Dashboard, phải nhập mật khẩu."])
    if c.to_state is SafetyState.PAUSED:
        return message(WARN, "TẠM DỪNG (PAUSED)", env, c.at, [
            f"Lý do: {reason(c.reason_code)}.", f"Người dừng: {who}.",
            "Bot không mở lệnh mới tới khi bạn mở lại trên Dashboard."])
    was = "HALTED" if c.from_state is SafetyState.HALTED else "PAUSED"
    held = f" {span(c.at - row.previous_at)}" if row.previous_at is not None else ""
    return message(GOOD, "ĐÃ MỞ LẠI (ACTIVE)", env, c.at, [
        f"Người mở: {who}. Trước đó {was}{held}.",
        "Không phải bạn? Vào Dashboard bấm HALT ngay."])


def safety_now(row: SafetyRow | None, now: datetime) -> str:
    if row is None:
        return "Safety: PAUSED (chưa mở lần nào)."
    c = row.change
    return f"Safety: {c.to_state.value} từ {clock(c.at, now)}, lý do: {reason(c.reason_code)}."


# --- bộ lọc sàn ----------------------------------------------------------------------------------

PLACE = {BinanceEnv.MAINNET: "sàn thật", BinanceEnv.TESTNET: "Testnet"}
FIELD = {
    "status": "trạng thái", "contract_type": "loại hợp đồng", "margin_asset": "tài sản ký quỹ",
    "delivery_at": "ngày gỡ cặp", "tick_size": "bước giá", "min_price": "giá nhỏ nhất",
    "max_price": "giá lớn nhất", "step_size": "bước khối lượng",
    "min_qty": "khối lượng nhỏ nhất", "max_qty": "khối lượng lớn nhất",
    "market_step_size": "bước khối lượng, lệnh thị trường",
    "market_min_qty": "khối lượng nhỏ nhất, lệnh thị trường",
    "market_max_qty": "khối lượng lớn nhất, lệnh thị trường",
    "min_notional": "giá trị lệnh nhỏ nhất (USDT)",
    "percent_up": "giá lệnh tối đa, so với mark price",
    "percent_down": "giá lệnh tối thiểu, so với mark price",
    "trigger_protect": "ngưỡng bảo vệ lệnh chờ",
    "market_take_bound": "giới hạn trượt lệnh thị trường",
    "liquidation_fee": "phí thanh lý", "max_orders": "số lệnh chờ tối đa",
    "order_types": "loại lệnh",
}


def _value(v: Any) -> str:
    if isinstance(v, datetime):
        return "không có" if v >= PERPETUAL_END else f"{v.astimezone(VN):%H:%M %d/%m/%Y}"
    return number(v) if isinstance(v, Decimal | int) else str(v)


def rules_diff(old: SymbolRules, new: SymbolRules) -> list[str]:
    out = []
    for k in new.changed_from(old):
        a, b = getattr(old, k), getattr(new, k)
        if isinstance(a, frozenset):
            gone, more = ", ".join(sorted(a - b)), ", ".join(sorted(b - a))
            change = "; ".join(x for x in (f"bỏ {gone}" if gone else "",
                                           f"thêm {more}" if more else "") if x)
        else:
            change = f"{_value(a)} → {_value(b)}"
        out.append(f"{FIELD.get(k, k)}: {change}")
    return out


# --- sự cố ---------------------------------------------------------------------------------------

#: loại sự cố → (tiêu đề khi bắt đầu, tiêu đề khi hết).
TITLES = {
    "IP_BANNED": ("BINANCE CẤM IP (418)", "HẾT BỊ BINANCE CẤM IP"),
    "KEY_UNSAFE": ("KHÓA API SAI QUYỀN", "KHÓA API ĐÃ ĐÚNG QUYỀN"),
    "PAIR_GONE": ("CẶP BỊ GỠ HOẶC NGỪNG GIAO DỊCH", "CẶP GIAO DỊCH LẠI BÌNH THƯỜNG"),
    "DB_ERROR": ("CƠ SỞ DỮ LIỆU LỖI", "CƠ SỞ DỮ LIỆU CHẠY LẠI"),
    "DISK_FULL": ("Ổ ĐĨA SẮP HẾT CHỖ", "Ổ ĐĨA ĐÃ CÓ CHỖ"),
    "DISK_WARN": ("Ổ ĐĨA GẦN ĐẦY", "Ổ ĐĨA ĐÃ CÓ CHỖ"),
    "DATA_LOST": ("MẤT DỮ LIỆU BINANCE", "CÓ LẠI DỮ LIỆU BINANCE"),
    "MAINTENANCE": ("BINANCE BẢO TRÌ", "BINANCE HẾT BẢO TRÌ"),
    "RATE_LIMITED": ("BINANCE CHẶN VÌ GỌI QUÁ NHIỀU (429)", "BINANCE HẾT CHẶN (429)"),
    "CLOCK_SKEW": ("LỆCH ĐỒNG HỒ", "ĐỒNG HỒ ĐÃ ĐÚNG"),
    "KEY_UNKNOWN": ("CHƯA KIỂM ĐƯỢC KHÓA API", "ĐÃ KIỂM ĐƯỢC KHÓA API"),
    "BACKUP_BAD": ("SAO LƯU LỖI", "SAO LƯU ĐÃ CHẠY LẠI"),
    "BACKUP_MISSING": ("CHƯA THẤY BẢN SAO LƯU", "ĐÃ CÓ BẢN SAO LƯU"),
    "JOB_BAD": ("PHẦN PHÂN TÍCH LỖI", "PHẦN PHÂN TÍCH CHẠY LẠI"),
    "LOOP_STOPPED": ("BỘ ĐIỀU PHỐI ĐỨNG", "BỘ ĐIỀU PHỐI CHẠY LẠI"),
    "NEWS_UNREAD": ("KHÔNG ĐỌC ĐƯỢC LỊCH TIN", "ĐỌC LẠI ĐƯỢC LỊCH TIN"),
    "RESTART_LOOP": ("BOT KHỞI ĐỘNG LẠI LIÊN TỤC", "BOT HẾT KHỞI ĐỘNG LẠI LIÊN TỤC"),
}

DATA_REASON = {
    "PRICE_STALE": "Giá đứng", "CANDLES_BAD": "Nến trễ hoặc thiếu",
    "PAIR_UNUSABLE": "Không đọc được bộ lọc sàn",
    "MAINTENANCE_UNKNOWN": "Không biết sàn có bảo trì hay không",
}
KEY_REASON = {
    "ENABLEWITHDRAWALS_ON": "khóa có quyền RÚT TIỀN, hãy tắt trên Binance",
    "IPRESTRICT_OFF": "khóa chưa giới hạn IP",
    "ENABLEFUTURES_OFF": "khóa chưa bật quyền Futures",
    "ENABLEINTERNALTRANSFER_ON": "khóa có quyền chuyển tiền nội bộ",
    "PERMITSUNIVERSALTRANSFER_ON": "khóa có quyền Universal Transfer",
    "KEY_REJECTED": "Binance từ chối khóa",
}
JOB = {"TECHNICAL": "Phân tích kỹ thuật", "REGIME": "Trạng thái thị trường", "EVENT": "Sự kiện",
       "POSITIONING": "Vị thế", "NEWS": "Tin Fed", "STRATEGY": "Chiến lược"}
EVENT = {"FOMC_STATEMENT": "quyết định lãi suất Fed", "FOMC_PRESS_CONFERENCE": "họp báo Fed",
         "FOMC_MINUTES": "biên bản họp Fed", "CPI": "CPI", "NFP": "việc làm Mỹ (NFP)",
         "PCE": "PCE", "GDP": "GDP"}
DISK = {"docker": "Ổ Docker (chứa DB)", "backup": "Ổ chứa bản sao lưu"}


#: Bot làm đúng luật, không phải sự cố: chỉ đếm trong tin tóm tắt.
BLOCK_RULE = {
    "CALENDAR_HIGH": "tin mạnh", "CALENDAR_MEDIUM": "tin vừa",
    "CALENDAR_WHOLE_DAY": "tin chưa rõ giờ", "FED_UNSCHEDULED": "thông cáo Fed ngoài lịch",
    "SPREAD_WIDE": "chênh lệch mua/bán giãn", "FUNDING_HIGH": "funding cao",
    "VOLATILITY": "giá chạy mạnh",
}


# --- đề xuất lệnh --------------------------------------------------------------------------------

REFUSAL = {
    "SYMBOL_BLOCKED": "sàn không cho giao dịch cặp này",
    "FILTERS_CONFLICT": "bộ lọc khối lượng của sàn mâu thuẫn nhau",
    "STOP_WRONG_SIDE": "giá đã qua SL", "STOP_OFF_TICK": "SL không đúng bước giá",
    "PRICE_OUT_OF_RANGE": "giá ngoài khoảng sàn cho phép",
    "BUDGET_TOO_SMALL": "lệnh nhỏ nhất của sàn vẫn lỗ quá mức cho phép",
    "ORDER_TOO_LARGE": "lệnh lớn hơn bảng ký quỹ",
    "STOP_TOO_FAR": "SL quá xa, giá thanh lý không đủ khoảng đệm",
    "MARGIN_TOO_SMALL": "không đủ tiền ký quỹ",
}
ENTRY_PROBLEM = {
    "NOT_YET_KNOWN": "đề xuất chưa có hiệu lực", "EXPIRED": "đề xuất đã hết hạn",
    "BACK_INSIDE": "giá đã quay lại dưới đỉnh hoặc trên đáy vừa phá",
    "TOO_FAR": "giá đã chạy quá xa giá tín hiệu",
}


# --- lịch tin ------------------------------------------------------------------------------------

ESTIMATE = {"ADVANCE": "ước tính lần 1", "SECOND": "ước tính lần 2", "THIRD": "ước tính lần 3"}


def _release(r: CalendarRow) -> str:
    """vd. ``GDP quý 3/2026 (ước tính lần 3)``. Kỳ lạ thì chép nguyên, không đoán."""
    period, about = str(r.detail.get("period") or ""), ""
    year, sep, part = period.partition("Q" if "Q" in period else "-")
    if sep and year.isdigit() and part.isdigit():
        about = f" {'quý' if sep == 'Q' else 'tháng'} {int(part)}/{year}"
    elif period:
        about = f" {period}"
    est = r.detail.get("estimate")
    return EVENT.get(r.event, r.event) + about + (f" ({ESTIMATE.get(est, est)})" if est else "")


def releases(rows: Sequence[CalendarRow], now: datetime) -> list[str]:
    """Mỗi giờ ra tin một dòng, giờ VN. Chưa rõ giờ thì nói rõ là ngày bên Mỹ."""
    out, today = [], now.astimezone(VN).date()
    for (at, all_day), same in groupby(sorted(rows, key=lambda r: (r.event_at, r.key)),
                                       key=lambda r: (r.event_at, r.all_day)):
        t = at.astimezone(VN)
        gap = (t.date() - today).days
        day = {0: "hôm nay", 1: "ngày mai"}.get(gap, f"{t:%d/%m}")
        when = f"Ngày {t:%d/%m} bên Mỹ, chưa rõ giờ" if all_day else f"{t:%H:%M} {day}"
        out.append(f"{when}: {'; '.join(_release(r) for r in same)}.")
    return out


def opened(kind: str, env: str, now: datetime, lines: Sequence[str], about: str, *, urgent: bool,
           since: datetime, again: bool) -> str:
    title = ("LẠI " if again else "") + TITLES[kind][0]
    tail = [f"Bắt đầu từ {clock(since, now)}."] if now - since >= timedelta(minutes=1) else []
    return message(BAD if urgent else WARN, title, env, now,
                   [*lines, *tail, "Hết thì tôi nhắn."], about)


def closed(kind: str, env: str, now: datetime, about: str, *, reported: datetime,
           since: datetime | None, until: datetime | None, times: int, lines: Sequence[str]) -> str:
    """``since`` / ``until`` = ``None``: sự cố bắt đầu hoặc hết lúc bot đang tắt."""
    if since is not None and until is not None:
        first = f"Bị từ {clock(since, now)} tới {clock(until, now)}"
        first += f", chập chờn {times} lần." if times > 1 else "."
    elif until is not None:
        first = f"Đã báo lúc {clock(reported, now)}, hết lúc {clock(until, now)}."
    else:
        first = f"Đã báo lúc {clock(reported, now)}, hết trong lúc bot tắt."
    return message(GOOD, TITLES[kind][1], env, now, [first, *lines], about)
