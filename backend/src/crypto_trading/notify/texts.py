"""Lời văn của tin Telegram (NTF-02). Hàm thuần: nhận số liệu, trả chữ. Mẫu tin ở
``docs/thiet-ke/14-thong-bao-telegram.md``.

Mọi tin một khung (DEC-55): **trên** là cảnh báo, **giữa** là nội dung, **dưới cùng** là thời gian
kèm nơi chạy. Viết cho người đọc, không cho người lập trình: không mã lỗi, không tên container,
không tên trạng thái nội bộ (test quét). Chi tiết kỹ thuật nằm trong log và DB. Không có lời khuyên
mua bán; thiếu số nào thì nói là thiếu."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import groupby

from crypto_trading.common.enums import BinanceEnv, SafetyState
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.notify.notice import VN
from crypto_trading.storage.alerts import SafetyRow
from crypto_trading.storage.official import CalendarRow

BAD, WARN, GOOD = "🚨", "⚠️", "✅"
HELLO, SUMMARY, NEWS, ORDER, TEST = "🔔", "📋", "📅", "💡", "🧪"
CLOCK = "🕒"
WHERE = {"TESTNET": "Testnet", "MAINNET": "Sàn thật"}
#: ``Notice`` giữ tối đa 3000 ký tự; cắt ở phần giữa để dòng thời gian không bao giờ mất.
MAX_CONTENT = 2700

NO_NEW = "⛔ Bot tạm không mở lệnh mới."
NO_WATCH = "Lúc đó bot không theo dõi thị trường và không có cảnh báo."
UNSURE = "♻️ Tin này có thể đã tới rồi, gửi lại cho chắc."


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
    content = "\n".join(lines)
    if len(content) > MAX_CONTENT:
        content = content[:MAX_CONTENT - 1] + "…"
    return "\n\n".join([
        f"{mark} {title}" + (f" · {about}" if about else ""), content,
        f"{CLOCK} {at.astimezone(VN):%H:%M · %d/%m/%Y} · {WHERE.get(env, env)}"])


def extend(body: str, lines: Sequence[str]) -> str:
    """Thêm dòng vào cuối phần nội dung, trước dòng thời gian."""
    if not lines:
        return body
    head, _, foot = body.rpartition("\n\n")
    more = "\n".join(lines)
    return f"{head}\n{more}\n\n{foot}" if head and foot.startswith(CLOCK) else f"{body}\n{more}"


# --- Safety --------------------------------------------------------------------------------------

REASON = {
    "KILL_SWITCH": "nút Dừng khẩn trên Dashboard được bấm",
    "USER_PAUSE": "nút Tạm dừng trên Dashboard được bấm",
    "USER_RESUME": "nút Mở lại trên Dashboard được bấm",
    "IP_BANNED": "Binance tạm cấm bot truy cập",
    "API_KEY_UNSAFE": "khóa Binance của bot không an toàn",
    "STARTUP_REQUIRES_REVIEW": "app vừa khởi động lại, chờ bạn xem rồi mở",
    "STARTUP_RELOCK": "app vừa khởi động lại, chờ bạn xem rồi mở",
    "DAILY_LOSS_LIMIT": "đã lỗ tới mức tối đa trong ngày, từ 7 giờ sáng mới mở lại được",
    "DAILY_LOSS_NO_ROOM": "mức lỗ còn lại trong ngày không đủ cho lệnh nhỏ nhất, từ 7 giờ sáng mới "
                          "mở lại được",
    "WEEKLY_LOSS_NO_ROOM": "mức lỗ còn lại trong tuần không đủ cho lệnh nhỏ nhất, từ 7 giờ sáng "
                           "thứ Hai mới mở lại được",
    "WEEKLY_LOSS_LIMIT": "đã lỗ tới mức tối đa trong tuần, từ 7 giờ sáng thứ Hai mới mở lại được",
}
STATE = {SafetyState.HALTED: "dừng khẩn", SafetyState.PAUSED: "tạm dừng",
         SafetyState.ACTIVE: "hoạt động"}


def reason(code: str) -> str:
    if code.startswith("BREAK_GLASS"):
        return "lệnh dừng khẩn được chạy trên máy"
    return REASON.get(code, "xem trên Dashboard")


def safety(row: SafetyRow, env: str) -> str:
    c = row.change
    if c.to_state is SafetyState.HALTED:
        return message(BAD, "BOT ĐÃ DỪNG KHẨN", env, c.at, [
            f"Lý do: {reason(c.reason_code)}.", NO_NEW,
            "👉 Muốn chạy lại: vào Dashboard bấm Mở lại, cần nhập mật khẩu."])
    if c.to_state is SafetyState.PAUSED:
        return message(WARN, "BOT TẠM DỪNG", env, c.at, [
            f"Lý do: {reason(c.reason_code)}.", NO_NEW,
            "👉 Muốn chạy lại: vào Dashboard bấm Mở lại."])
    held = f" {span(c.at - row.previous_at)}" if row.previous_at is not None else ""
    return message(GOOD, "BOT HOẠT ĐỘNG LẠI", env, c.at, [
        f"Bot được mở lại sau khi {STATE.get(c.from_state, 'dừng')}{held}.",
        "👉 Không phải bạn mở? Vào Dashboard bấm Dừng khẩn ngay."])


def safety_now(row: SafetyRow | None, now: datetime) -> str:
    if row is None:
        return "🤖 Bot: đang tạm dừng, chưa mở lần nào."
    c = row.change
    return (f"🤖 Bot: đang {STATE[c.to_state]} từ {clock(c.at, now)}, "
            f"lý do: {reason(c.reason_code)}.")


# --- quy định của sàn ----------------------------------------------------------------------------

PLACE = {BinanceEnv.MAINNET: "sàn thật", BinanceEnv.TESTNET: "Testnet"}
FIELD = {
    "status": "trạng thái giao dịch", "contract_type": "loại hợp đồng",
    "margin_asset": "tiền ký quỹ", "delivery_at": "ngày gỡ cặp", "tick_size": "bước giá",
    "min_price": "giá nhỏ nhất", "max_price": "giá lớn nhất", "step_size": "bước khối lượng",
    "min_qty": "khối lượng nhỏ nhất", "max_qty": "khối lượng lớn nhất",
    "market_step_size": "bước khối lượng", "market_min_qty": "khối lượng nhỏ nhất",
    "market_max_qty": "khối lượng lớn nhất", "min_notional": "giá trị lệnh nhỏ nhất",
    "percent_up": "khoảng giá được đặt", "percent_down": "khoảng giá được đặt",
    "trigger_protect": "bảo vệ lệnh chờ", "market_take_bound": "giới hạn trượt giá",
    "liquidation_fee": "phí thanh lý", "max_orders": "số lệnh chờ tối đa",
    "order_types": "loại lệnh",
}


def rules_change(old: SymbolRules, new: SymbolRules) -> str:
    return ", ".join(dict.fromkeys(FIELD.get(k, "quy định khác") for k in new.changed_from(old)))


# --- sự cố ---------------------------------------------------------------------------------------

#: loại sự cố → (tiêu đề khi bắt đầu, tiêu đề khi hết).
TITLES = {
    "IP_BANNED": ("BINANCE TẠM CẤM BOT", "BINANCE HẾT CẤM BOT"),
    "KEY_UNSAFE": ("KHÓA BINANCE KHÔNG AN TOÀN", "KHÓA BINANCE ĐÃ AN TOÀN"),
    "PAIR_GONE": ("CẶP NGỪNG GIAO DỊCH", "CẶP GIAO DỊCH LẠI BÌNH THƯỜNG"),
    "DB_ERROR": ("KHO DỮ LIỆU CỦA APP BỊ LỖI", "KHO DỮ LIỆU ĐÃ CHẠY LẠI"),
    "DISK_FULL": ("Ổ ĐĨA SẮP HẾT CHỖ", "Ổ ĐĨA ĐÃ CÓ CHỖ"),
    "DISK_WARN": ("Ổ ĐĨA GẦN ĐẦY", "Ổ ĐĨA ĐÃ CÓ CHỖ"),
    "DATA_LOST": ("MẤT DỮ LIỆU GIÁ", "CÓ LẠI DỮ LIỆU GIÁ"),
    "MAINTENANCE": ("BINANCE ĐANG BẢO TRÌ", "BINANCE HẾT BẢO TRÌ"),
    "RATE_LIMITED": ("BINANCE HẠN CHẾ BOT", "BINANCE HẾT HẠN CHẾ BOT"),
    "CLOCK_SKEW": ("ĐỒNG HỒ MÁY SAI GIỜ", "ĐỒNG HỒ MÁY ĐÃ ĐÚNG GIỜ"),
    "KEY_UNKNOWN": ("CHƯA KIỂM TRA ĐƯỢC KHÓA BINANCE", "ĐÃ KIỂM TRA ĐƯỢC KHÓA BINANCE"),
    "BACKUP_BAD": ("SAO LƯU BỊ LỖI", "SAO LƯU ĐÃ CHẠY LẠI"),
    "BACKUP_MISSING": ("KHÔNG THẤY BẢN SAO LƯU", "ĐÃ THẤY BẢN SAO LƯU"),
    "JOB_BAD": ("PHẦN PHÂN TÍCH BỊ LỖI", "PHẦN PHÂN TÍCH ĐÃ CHẠY LẠI"),
    "LOOP_STOPPED": ("BOT NGỪNG PHÂN TÍCH", "BOT PHÂN TÍCH LẠI"),
    "NEWS_UNREAD": ("KHÔNG ĐỌC ĐƯỢC LỊCH TIN MỸ", "ĐỌC LẠI ĐƯỢC LỊCH TIN MỸ"),
    "RESTART_LOOP": ("APP KHỞI ĐỘNG LẠI LIÊN TỤC", "APP ĐÃ CHẠY ỔN ĐỊNH"),
}

DATA_REASON = {
    "PRICE_STALE": "Giá đứng yên", "CANDLES_BAD": "Biểu đồ giá bị trễ hoặc thiếu",
    "PAIR_UNUSABLE": "Không đọc được quy định của sàn",
    "MAINTENANCE_UNKNOWN": "Không biết Binance có đang bảo trì không",
}
KEY_REASON = {
    "ENABLEWITHDRAWALS_ON": "Khóa đang cho phép RÚT TIỀN.",
    "IPRESTRICT_OFF": "Khóa chưa giới hạn máy được dùng.",
    "ENABLEFUTURES_OFF": "Khóa chưa được phép giao dịch Futures.",
    "ENABLEINTERNALTRANSFER_ON": "Khóa đang cho phép chuyển tiền nội bộ.",
    "PERMITSUNIVERSALTRANSFER_ON": "Khóa đang cho phép chuyển tiền giữa các ví.",
    "KEY_REJECTED": "Binance không nhận khóa này.",
}
JOB = {"TECHNICAL": "Phân tích kỹ thuật", "REGIME": "Trạng thái thị trường",
       "EVENT": "Phân tích sự kiện", "POSITIONING": "Vị thế thị trường",
       "NEWS": "Đọc tin Fed", "STRATEGY": "Tính chiến lược"}
EVENT = {"FOMC_STATEMENT": "quyết định lãi suất Fed", "FOMC_PRESS_CONFERENCE": "họp báo Fed",
         "FOMC_MINUTES": "biên bản họp Fed", "CPI": "CPI", "NFP": "việc làm Mỹ (NFP)",
         "PCE": "PCE", "GDP": "GDP"}
MODE = {"BACKTEST": "chạy trên dữ liệu cũ", "PAPER": "giả lập",
        "SHADOW": "chạy theo giá thật, không gửi lệnh", "LIVE": "LỆNH THẬT"}
DISK = {"docker": "Ổ chứa dữ liệu app", "backup": "Ổ chứa bản sao lưu"}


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
    "FILTERS_CONFLICT": "quy định khối lượng của sàn mâu thuẫn nhau",
    "STOP_WRONG_SIDE": "giá đã qua SL", "STOP_OFF_TICK": "SL không đúng bước giá",
    "PRICE_OUT_OF_RANGE": "giá ngoài khoảng sàn cho phép",
    "BUDGET_TOO_SMALL": "lệnh nhỏ nhất của sàn vẫn lỗ quá mức cho phép",
    "ORDER_TOO_LARGE": "lệnh lớn hơn mức sàn cho phép",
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
    title = TITLES[kind][0] + (" (LẦN NỮA)" if again else "")
    tail = [f"Bắt đầu từ {clock(since, now)}."] if now - since >= timedelta(minutes=1) else []
    return message(BAD if urgent else WARN, title, env, now, [*lines, *tail], about)


def closed(kind: str, env: str, now: datetime, about: str, *, reported: datetime,
           since: datetime | None, until: datetime | None, times: int, lines: Sequence[str]) -> str:
    """``since`` / ``until`` = ``None``: sự cố bắt đầu hoặc hết lúc app đang tắt."""
    if since is not None and until is not None:
        a, b = clock(since, now), clock(until, now)
        first = f"Bị lúc {a}" if a == b else f"Bị từ {a} tới {b}"
        first += f", chập chờn {times} lần." if times > 1 else "."
    elif until is not None:
        first = f"Đã báo lúc {clock(reported, now)}, hết lúc {clock(until, now)}."
    else:
        first = f"Đã báo lúc {clock(reported, now)}, hết trong lúc app tắt."
    return message(GOOD, TITLES[kind][1], env, now, [first, *lines], about)
