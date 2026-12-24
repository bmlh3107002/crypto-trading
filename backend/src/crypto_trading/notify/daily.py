"""Tin tóm tắt mỗi sáng và nhắc trước tin mạnh (NTF-04, DEC-49). ``AlertWatcher`` gọi mỗi nhịp.

- Tóm tắt: 07:00 giờ VN, mỗi ngày một tin. Trễ quá 3 giờ thì bỏ. Đây cũng là cách duy nhất người
  dùng biết bot còn sống (DEC-50), nên một nguồn hỏng chỉ mất **dòng của nó**, không mất cả tin.
- Nhắc: 30 phút trước tin mạnh (cách xếp của DEC-20). Các tin ra trong vòng 30 phút sau đó nằm chung
  một tin nhắc (quyết định lãi suất và họp báo Fed).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from crypto_trading.common.enums import TradingMode
from crypto_trading.notify import texts
from crypto_trading.notify.bot_trades import BOT
from crypto_trading.notify.my_day import MyDay
from crypto_trading.notify.notice import BOT_DRILL, REPEAT, VN, Notice, notice_id
from crypto_trading.notify.orders import ORDER, enabled
from crypto_trading.ops.backup_status import BackupInfo
from crypto_trading.ops.disk import DiskUsage
from crypto_trading.ops.key_monitor import KeyCheckMonitor
from crypto_trading.orchestrator.jobs import JobState
from crypto_trading.safety.entry_gate import BlockReason, EntryGate, block_window, importance
from crypto_trading.storage.alerts import AlertFacts
from crypto_trading.storage.block_log import BLOCKED, START, LogRow
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.notices import NoticeStore, Once
from crypto_trading.storage.official import CalendarRow, CalendarStore

log = logging.getLogger("crypto_trading.alerts")

SUMMARY, REMIND = "SUMMARY", "REMIND"
AT, LATE = time(7, 0), timedelta(hours=3)
#: 07:00 cũng là lúc ngày của sổ lãi lỗ vừa hết: chờ đọc xong ngày đó, nhưng không quá chừng này.
WAIT = timedelta(minutes=10)
DAY, AHEAD = timedelta(hours=24), timedelta(hours=48)
BEFORE = TOGETHER = timedelta(minutes=30)
#: Ngày đổi giờ mùa đông ở New York dài 25 giờ.
LOOKBACK = timedelta(hours=26)
#: Chừng này sau khi khởi động: đang nạp giá, chưa phải là đứt.
LOADING = timedelta(minutes=3)

R = BlockReason
DATA = {r.value for r in (R.PRICE_STALE, R.CANDLES_BAD, R.PAIR_UNUSABLE, R.MAINTENANCE_UNKNOWN)}


@dataclass(frozen=True)
class DailySources:
    gate: EntryGate
    calendar: CalendarStore
    facts: AlertFacts
    store: NoticeStore
    job_log: JobLogStore
    mode: Callable[[], TradingMode]
    backup: Callable[[], BackupInfo]
    disks: Callable[[], Sequence[DiskUsage]]
    key: KeyCheckMonitor | None = None
    #: Một dòng về các lệnh người dùng đang giữ; ``None`` = không giữ lệnh nào.
    holding: Callable[[], str | None] | None = None
    #: Lệnh người dùng tự đánh (MAN-06); ``None`` = chưa cài khóa xem tài khoản.
    mine: MyDay | None = None
    #: Bot tự đánh bằng tiền giả (EXE-06); ``None`` = chưa cài.
    bot: Callable[[datetime], list[str]] | None = None


def episodes(rows: Sequence[LogRow], group: Callable[[LogRow], str | None], now: datetime, *,
             skip_loading: bool = False) -> Counter[str]:
    """Đếm số **lần** chặn theo nhóm từ nhật ký (cũ → mới). Hai cặp cùng bị một lúc là một lần; đang
    bị mà backend khởi động lại thì vẫn là lần cũ. ``skip_loading``: không đếm lần tự hết trong lúc
    backend đang nạp giá."""
    out: Counter[str] = Counter()
    held: dict[str, set[tuple]] = {}
    fresh: set[str] = set()  # nhóm vừa bị trong lúc nạp, chưa chắc là đứt
    cut: set[str] = set()  # nhóm đang bị lúc backend tắt
    boot: datetime | None = None

    def loaded(at: datetime) -> None:
        if boot is not None and at - boot >= LOADING:
            out.update(fresh)
            fresh.clear()
    for r in rows:
        loaded(r.at)
        if r.kind == START:
            cut, boot = {g for g, keys in held.items() if keys and g not in fresh}, r.at
            held.clear()
            fresh.clear()
            continue
        g = group(r)
        if g is None:
            continue
        keys = held.setdefault(g, set())
        if r.kind != BLOCKED:
            keys.discard(r.key)
            if not keys:
                fresh.discard(g)
        else:
            if not keys:
                loading = boot is not None and r.at - boot < LOADING
                if loading and g in cut:
                    pass
                elif loading and skip_loading:
                    fresh.add(g)
                else:
                    out[g] += 1
                cut.discard(g)
            keys.add(r.key)
    loaded(now)
    return out


def clusters(rows: Sequence[CalendarRow]) -> list[list[CalendarRow]]:
    """Gom tin quanh từng tin mạnh: tin mạnh đầu tiên và mọi tin có giờ ra trong ``TOGETHER`` sau
    nó. Tin chưa rõ giờ không nhắc được (đã nằm trong tin tóm tắt)."""
    timed = sorted((r for r in rows if not r.all_day and not r.removed),
                   key=lambda r: (r.event_at, r.key))
    out: list[list[CalendarRow]] = []
    for r in timed:
        if out and r.event_at - out[-1][0].event_at <= TOGETHER:
            out[-1].append(r)
        elif importance(r.event, r.detail.get("estimate")) is R.CALENDAR_HIGH:
            out.append([r])
    for c in out:  # tin vừa ra cùng phút với tin mạnh nhưng đứng trước theo tên
        c[:0] = [r for r in timed if r.event_at == c[0].event_at and r not in c]
    return out


class Daily:
    def __init__(self, src: DailySources, env: str) -> None:
        self._src, self._env = src, env
        self._once = Once(src.store.known)

    # --- nhắc tin ---------------------------------------------------------------------------------

    def reminders(self, now: datetime) -> list[Notice]:
        """DB hỏng → ném lỗi, nhịp sau thử lại."""
        rows = self._src.calendar.read(as_of=now, start=now - 2 * TOGETHER,
                                       end=now + BEFORE + TOGETHER + timedelta(minutes=1))
        near = {notice_id(REMIND, "", c[0].event_at.isoformat()): c for c in clusters(rows)
                if c[0].event_at - BEFORE <= now < c[0].event_at}
        new, out = self._once.new(list(near)), []
        held = self._holding() if new else []
        for nid, c in near.items():
            if nid not in new:
                continue
            windows = [block_window(r) for r in c]
            out.append(Notice(nid, REMIND, now, texts.message(
                texts.NEWS, "SẮP CÓ TIN KINH TẾ MỸ", self._env, now, [
                    *texts.releases(c, now),
                    f"⛔ Bot không mở lệnh mới từ "
                    f"{texts.clock(min(w[1] for w in windows), now)} tới "
                    f"{texts.clock(max(w[2] for w in windows), now)}.", *held]),
                expires_at=c[0].event_at))
        self._once.done(new)
        return out

    def _holding(self) -> list[str]:
        try:
            line = self._src.holding() if self._src.holding is not None else None
        except Exception as e:  # noqa: BLE001 — thiếu dòng này thì vẫn phải nhắc tin
            log.error("không xem được lệnh đang giữ", extra={"error_type": type(e).__name__})
            return []
        return [line] if line else []

    # --- tóm tắt ----------------------------------------------------------------------------------

    def summary(self, now: datetime, open_: Mapping[str, Notice]) -> list[Notice]:
        """``open_``: sự cố đang mở. Gọi khi đã qua lúc nạp giá, đủ để nói về tình trạng dữ liệu."""
        day = now.astimezone(VN).date()
        start = datetime.combine(day, AT, tzinfo=VN)
        nid = notice_id(SUMMARY, "", day.isoformat())
        if not start <= now < start + LATE or not self._once.new([nid]):
            return []
        mine = self._src.mine
        if mine is not None and now < start + WAIT and not mine.ready(now):
            return []
        lines: list[str] = []
        for name, part in (
                ("🤖 Bot", self._safety), ("🔔 Cảnh báo", lambda t: self._alerts(t, open_)),
                ("📈 Dữ liệu giá", self._data), ("🧠 Phân tích", self._jobs),
                ("💾 Sao lưu", self._backup),
                ("💽 Ổ đĩa", self._disk), ("🔑 Khóa Binance", self._key),
                ("📅 Tin Mỹ", self._calendar),
                *((("🧪 Bot tiền giả", self._src.bot),) if self._src.bot is not None else ()),
                *((("💰 Lệnh của bạn", mine.lines),) if mine is not None else ())):
            try:
                lines += part(now)
            except Exception as e:  # noqa: BLE001 — tin này là dấu hiệu bot còn sống
                log.error("không soạn được một dòng tóm tắt",
                          extra={"part": name, "error_type": type(e).__name__})
                lines.append(f"{name}: không đọc được.")
        self._once.done([nid])
        return [Notice(nid, SUMMARY, now, texts.message(
            texts.SUMMARY, "TÓM TẮT 24 GIỜ", self._env, now, lines), expires_at=start + LATE)]

    def _safety(self, now: datetime) -> list[str]:
        mark = self._src.facts.safety_mark(now)
        last = self._src.facts.safety_after(mark - 1)[-1:] if mark else []
        return [texts.safety_now(last[0] if last else None, now),
                f"💼 Chế độ: {texts.MODE[self._src.mode().value]}. " + (
                    "Bot chỉ tự đánh bằng tiền giả trên sàn thử." if self._src.bot is not None else
                    "Bot chưa có phần đặt lệnh nên không tự vào lệnh nào."),
                f"🎯 Chiến lược đã đạt bài kiểm: {', '.join(sorted(enabled())) or 'chưa có'}."]

    def _alerts(self, now: datetime, open_: Mapping[str, Notice]) -> list[str]:
        n, heavy = self._src.store.opened_since(
            now - DAY, exclude=("HELLO", SUMMARY, REMIND, ORDER, REPEAT, BOT,
                                BOT_DRILL))
        out = ["🔔 Cảnh báo: " + ("không có." if not n else
               f"{n} tin" + (f", {heavy} tin nặng." if heavy else ", không có tin nặng."))]
        for x in sorted(open_.values(), key=lambda x: x.at):
            title = texts.TITLES[x.kind.partition(":")[0]][0]
            out.append(f"❗ Chưa hết: {title}, báo lúc {texts.clock(x.at, now)}.")
        return out

    def _data(self, now: datetime) -> list[str]:
        blocks = self._src.gate.blocks()
        have = {b.reason.value for b in blocks}
        if R.GATE_ERROR.value in have:
            state = "không xét được"
        else:
            state = "đang THIẾU" if have & DATA else "đang đủ"
        rows = self._src.facts.blocks_since(now - DAY)
        lost = episodes(rows, lambda r: "x" if r.reason in DATA else None, now,
                        skip_loading=True)["x"]
        out = [f"📈 Dữ liệu giá: {state}, "
               + (f"bị đứt {lost} lần." if lost else "không đứt lần nào.")]
        rule = episodes(rows, lambda r: r.reason if r.reason in texts.BLOCK_RULE else None, now)
        if rule:
            out.append("⛔ Tạm không mở lệnh theo luật: " + ", ".join(
                f"{texts.BLOCK_RULE[k]} {n} lần" for k, n in rule.most_common()) + ".")
        return out

    def _jobs(self, now: datetime) -> list[str]:
        jobs = self._src.job_log.recent(since=now - DAY, limit=5000)
        ok = sum(j.state is JobState.SUCCEEDED for j in jobs)
        dead = sum(j.state is JobState.DEAD for j in jobs)
        if not jobs:
            return ["🧠 Phân tích: không chạy lần nào."]
        return [f"🧠 Phân tích: xong {ok} lần, " + (f"LỖI {dead} lần." if dead else "không lỗi.")]

    def _backup(self, now: datetime) -> list[str]:
        b = self._src.backup()
        at = f" lúc {texts.clock(b.finished_at, now)}" if b.finished_at else ""
        return ["💾 Sao lưu: " + {
            "OK": f"xong{at}.", "FAILED": f"LỖI{at}.", "STALE": f"QUÁ HẠN, bản cuối{at}.",
            "DISABLED": "chưa bật."}.get(b.state, "KHÔNG THẤY bản nào.")]

    def _disk(self, now: datetime) -> list[str]:
        return [f"💽 {texts.DISK.get(d.name, 'Ổ đĩa')}: " + (
            "không đọc được." if d.used_pct is None
            else f"đã dùng {texts.number(d.used_pct)} %.") for d in self._src.disks()]

    def _key(self, now: datetime) -> list[str]:
        state = self._src.key.snapshot.status if self._src.key is not None else "NOT_APPLICABLE"
        return ["🔑 Khóa Binance: " + {
            "NOT_APPLICABLE": "chưa cần dùng.", "OK": "đúng quyền.",
            "FAILED": "SAI QUYỀN."}.get(state, "chưa kiểm được.")]

    def _calendar(self, now: datetime) -> list[str]:
        rows = [r for r in self._src.calendar.read(as_of=now, start=now - LOOKBACK,
                                                   end=now + AHEAD)
                if not r.removed and (block_window(r)[2] if r.all_day else r.event_at) > now]
        unknown = [texts.EVENT.get(b.event, b.event) for b in self._src.gate.blocks()
                   if b.reason is R.CALENDAR_UNKNOWN and b.event is not None]
        out = ["", "📅 Tin Mỹ 48 giờ tới:",
               *(f"• {r}" for r in texts.releases(rows, now))] if rows else \
            [] if unknown else ["📅 Tin Mỹ 48 giờ tới: không có tin lớn."]
        if unknown:
            out.append(f"❗ KHÔNG BIẾT giờ ra tin: {', '.join(unknown)}.")
        return out
