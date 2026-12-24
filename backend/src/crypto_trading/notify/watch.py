"""Luồng cảnh báo (NTF-02; case 8-C11 … 8-C15).

Thiết kế: ``docs/thiet-ke/14-thong-bao-telegram.md``. Mỗi ``TICK`` giây đọc trạng thái đang có rồi
xếp tin vào hàng đợi. **Chỉ đọc**: Safety, cổng chặn, nạp giá không gọi vào đây và không chờ luồng
này; nó chết thì chỉ mất tin nhắn.

- *Sự cố* (``RULES``): một tin lúc bắt đầu, một tin lúc hết. Đếm bằng **số nhịp tự thấy**, không
  bằng đồng hồ: máy ngủ 50 phút không phải mất giá 50 phút. Không xét được → giữ nguyên, không coi
  là hết.
- *Sự việc* (Safety đổi trạng thái, sàn đổi quy định, máy ngủ, app tắt lâu): mỗi việc một tin.
- *Lệnh người dùng đang mở* (``held.py``, MAN-04): cũng là sự cố, thêm nhắc lại khi chưa hết.
- Tin tóm tắt mỗi sáng và nhắc trước tin mạnh: ``daily.py``, chạy trong cùng nhịp.
- Mã tin tất định và nằm trong DB: khởi động lại không gửi lại, sự cố đang mở vẫn được báo hết.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy.exc import SQLAlchemyError

from crypto_trading.common.enums import BinanceEnv, SafetyState, SourceStatus
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.notify import texts
from crypto_trading.notify.bot_trades import BOT_RULES, BotTrades
from crypto_trading.notify.daily import Daily
from crypto_trading.notify.held import HELD_RULES, Held, is_held
from crypto_trading.notify.incident import FINE, UNKNOWN, WHOLE, Rule, Seen
from crypto_trading.notify.notice import Notice, notice_id, repeat_kind
from crypto_trading.notify.orders import Orders
from crypto_trading.ops.backup_status import BackupInfo
from crypto_trading.ops.clock import ClockMonitor
from crypto_trading.ops.disk import DISK_WARN_PCT, DiskUsage
from crypto_trading.ops.key_monitor import KeyCheckMonitor
from crypto_trading.orchestrator.jobs import JobRunner, JobState
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.safety.block_recorder import BlockRecorder
from crypto_trading.safety.entry_gate import BlockReason, EntryGate
from crypto_trading.storage.alerts import AlertFacts, RulesRow, SafetyRow
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.notices import NoticeStore

if TYPE_CHECKING:
    from binance_gateway.ratelimit import RateGuard

    from crypto_trading.ingestion.rules_feed import RulesFeed

log = logging.getLogger("crypto_trading.alerts")

TICK = 10.0
_MIN = timedelta(minutes=1)
PER_MIN = 6  # số nhịp trong một phút
#: Hai nhịp cách nhau chừng này → máy vừa ngủ, treo, hoặc giờ máy nhảy.
GAP = 5 * _MIN
CALM = 2 * PER_MIN
#: Mới báo máy ngủ trong chừng này → chạy ổn lâu hơn mới báo tiếp, gộp các lần chợp mắt.
SLEPT_AGAIN, CALM_AGAIN = 2 * 60 * _MIN, 15 * PER_MIN
#: Vừa khởi động hoặc vừa ngủ dậy: đang nạp lại giá, chưa xét.
WARM = 3 * PER_MIN
#: Hết sự cố rồi bị lại trong khoảng này → báo lại, nhưng phải tốt liền lâu hơn mới báo hết.
RELAPSE = 30 * _MIN
DOWN = 5 * _MIN
RESTARTS, RESTART_WINDOW = 3, 30 * _MIN
DISK_FULL_PCT = 95.0
#: Đang báo đầy thì phải xuống dưới ngưỡng thêm chừng này mới tính là hết.
DISK_SLACK = 1.0
JOB_WINDOW = timedelta(hours=24)
#: Nặng hơn mức đã báo trong chừng này lần đo liền → báo ngay.
WORSE = 2
#: Hết vì lệnh đã đóng: chừng này lần đọc là đủ; các tin báo hết khác của lệnh đó trong khoảng
#: này chỉ ghi lại, không gửi.
ENDED, SAME_END = 2, 5 * _MIN
HELLO = "HELLO"


RULES: Mapping[str, Rule] = {
    "IP_BANNED": Rule(urgent=True), "KEY_UNSAFE": Rule(urgent=True),
    "PAIR_GONE": Rule(urgent=True), "DB_ERROR": Rule(PER_MIN, urgent=True),
    "DISK_FULL": Rule(2, urgent=True), "DISK_WARN": Rule(2),
    "DATA_LOST": Rule(2 * PER_MIN), "MAINTENANCE": Rule(), "RATE_LIMITED": Rule(5 * PER_MIN),
    "CLOCK_SKEW": Rule(2, good=2, relapse_good=6),  # đếm theo lần đo, không theo nhịp
    "KEY_UNKNOWN": Rule(15 * PER_MIN), "BACKUP_BAD": Rule(), "BACKUP_MISSING": Rule(30 * PER_MIN),
    "JOB_BAD": Rule(), "LOOP_STOPPED": Rule(5 * PER_MIN), "NEWS_UNREAD": Rule(30 * PER_MIN),
    # Mỗi lần khởi động lại là đếm lại từ đầu, nên "hết" = một tiến trình sống đủ một giờ.
    "RESTART_LOOP": Rule(good=60 * PER_MIN),
    **HELD_RULES, **BOT_RULES,
}

R = BlockReason
DATA_REASONS = (R.PRICE_STALE, R.CANDLES_BAD, R.PAIR_UNUSABLE, R.MAINTENANCE_UNKNOWN)


@dataclass
class _Track:
    bad: int = 0
    good: int = 0
    times: int = 0
    since: datetime | None = None
    until: datetime | None = None
    stamp: object = None
    open: Notice | None = None
    about: str = ""
    need_good: int = 0
    closed_at: datetime | None = None
    level: int | None = None  # mức nặng đã báo; ``None``: tin mở từ lần chạy trước, chưa rõ
    worse: int = 0
    slot: int = 0  # lượt nhắc lại đã xong, đếm từ lúc báo


class Outbox(Protocol):
    def put(self, new: Sequence[Notice]) -> None: ...


@dataclass(frozen=True)
class Sources:
    """Chỗ đọc trạng thái. Thiếu nguồn nào thì không báo loại đó."""
    gate: EntryGate
    rules: RulesFeed | None = None
    guards: Sequence[RateGuard] = ()
    key: KeyCheckMonitor | None = None
    clock: ClockMonitor | None = None
    backup: Callable[[], BackupInfo] | None = None
    disks: Callable[[], Sequence[DiskUsage]] = tuple
    jobs: JobRunner | None = None
    job_log: JobLogStore | None = None
    scanner: EventScanner | None = None
    recorder: BlockRecorder | None = None
    symbols: tuple[str, ...] = ()
    held: Held | None = None
    bot: BotTrades | None = None


@dataclass
class _Memory:
    """Mốc đã đọc tới trong DB."""
    safety: int = 0
    rules: int = 0
    starts: list[datetime] = field(default_factory=list)


class AlertWatcher:
    def __init__(self, src: Sources, facts: AlertFacts, store: NoticeStore, out: Outbox,
                 env: BinanceEnv, *, daily: Daily | None = None,
                 orders: Orders | None = None, clock: Clock = utcnow) -> None:
        self._src, self._facts, self._store, self._out = src, facts, store, out
        self._daily, self._orders = daily, orders
        self._env, self._clock = env.value, clock
        self._started = clock()
        self._tracks: dict[str, _Track] = {}
        self._mem: _Memory | None = None
        self._last: datetime | None = None
        self._gaps: list[tuple[datetime, datetime]] = []
        self._calm = 0
        self._slept_at: datetime | None = None
        self._warm = WARM
        self._db_down = self._gate_error = False
        self._errors: dict[str, str] = {}
        self._ended: dict[str, datetime] = {}
        #: Lần xét xong gần nhất.
        self.checked_at: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # --- một nhịp ---------------------------------------------------------------------------------

    def run_once(self) -> list[Notice]:
        """Xét một nhịp, xếp tin mới vào hàng đợi và trả lại danh sách đó. Không ném lỗi."""
        now = self._clock()
        self._db_down = self._gate_error = False
        new = list(self._gap(now))
        if self._mem is None:
            new += self._try("load", self._load, now) or []
        if self._mem is not None:
            new += self._try("safety", self._safety, now) or []
            new += self._try("rules", self._rules, now) or []
        seen: dict[str, Seen] = {}
        for name, probe in (("gate", self._see_gate), ("guards", self._see_guards),
                            ("key", self._see_key), ("clock", self._see_clock),
                            ("backup", self._see_backup), ("disk", self._see_disk),
                            ("jobs", self._see_jobs), ("starts", self._see_starts),
                            ("held", self._see_held), ("bot", self._see_bot)):
            seen |= self._try(name, probe, now) or {}
        db = self._see_db()  # sau cùng: cần biết các lần đọc ở trên có hỏng vì DB không
        if db.bad:
            seen["LOOP_STOPPED"] = UNKNOWN  # cùng một nguyên nhân, một tin là đủ
        for key, s in (seen | {"DB_ERROR": db}).items():
            new += self._step(key, s, now)
        if self._orders is not None:
            new += self._try("orders", self._orders.due, now) or []
        if self._src.bot is not None:
            new += self._try("bot-trades", self._src.bot.due, now) or []
        if self._daily is not None:
            new += self._try("remind", self._daily.reminders, now) or []
            if not self._warm:
                open_ = {k: t.open for k, t in self._tracks.items() if t.open is not None}
                new += self._try("summary", lambda t: self._daily.summary(t, open_), now) or []
        self._warm = max(self._warm - 1, 0)
        self._last = now
        self._out.put(new)
        self.checked_at = now
        return new

    def _try(self, name: str, fn: Callable[[datetime], Any], now: datetime) -> Any:
        """Một nguồn hỏng không được làm mất cảnh báo từ các nguồn khác."""
        try:
            got = fn(now)
        except Exception as e:  # noqa: BLE001
            self._db_down |= isinstance(e, SQLAlchemyError)
            if self._errors.get(name) != type(e).__name__:
                log.error("không đọc được nguồn cảnh báo",
                          extra={"source": name, "error_type": type(e).__name__})
            self._errors[name] = type(e).__name__
            return None
        if self._errors.pop(name, None) is not None:
            log.info("đọc lại được nguồn cảnh báo", extra={"source": name})
        return got

    # --- sự cố ------------------------------------------------------------------------------------

    def _step(self, key: str, s: Seen, now: datetime) -> list[Notice]:
        t = self._tracks.setdefault(key, _Track())
        if s.bad is None or (s.stamp is not None and s.stamp == t.stamp):
            return []
        t.stamp = s.stamp
        kind = key.partition(":")[0]
        rule, env = RULES[kind], s.place or self._env
        if s.bad:
            if t.bad == 0:
                t.times += 1
                if t.open is None:
                    t.since, t.times = now, 1
            t.bad, t.good, t.until = t.bad + 1, 0, now
            if t.open is not None:
                return self._still_bad(key, s, t, now)
            if t.bad < rule.need or now - t.since < s.hold:
                return []
            again = t.closed_at is not None and timedelta(0) <= now - t.closed_at < RELAPSE
            t.need_good = rule.relapse_good if again else rule.good
            t.about, t.level = s.about, s.level
            t.open = Notice(
                notice_id(key, "", t.since.isoformat()), key, now,
                texts.opened(kind, env, now, s.lines, s.about, urgent=rule.urgent,
                             since=t.since, again=again), rule.urgent)
            return [t.open]
        t.bad, t.worse, t.good = 0, 0, t.good + 1
        if t.open is None or t.good < (ENDED if s.ended else t.need_good or rule.good):
            return []
        end = Notice(
            notice_id(key, "closed", t.open.notice_id), key, now,
            texts.closed(kind, env, now, t.about, reported=t.open.at, since=t.since,
                         until=t.until, times=t.times, lines=s.lines, title=s.ended),
            rule.urgent, closes=t.open.notice_id)  # tin mở nặng thì tin hết cũng không được bỏ
        self._tracks[key] = _Track(stamp=t.stamp, closed_at=now)
        return [self._once_per_group(end, s.group)]

    def _once_per_group(self, end: Notice, group: str | None) -> Notice:
        """Lệnh đóng thì mọi sự cố của nó cùng hết: gửi một tin, các tin sau chỉ ghi vào sổ (hết hạn
        ngay nên bên gửi bỏ qua)."""
        if group is None:
            return end
        last, near = self._ended.get(group), SAME_END
        if group == WHOLE:
            last, near = max(self._ended.values(), default=None), _MIN
        if last is not None and timedelta(0) <= end.at - last < near:
            return replace(end, expires_at=end.at + timedelta(microseconds=1))
        self._ended[group] = end.at
        return end

    def _still_bad(self, key: str, s: Seen, t: _Track, now: datetime) -> list[Notice]:
        """Đang mở mà vẫn xấu: nặng hơn thì báo ngay, không thì nhắc lại theo ``Rule.repeat``. Mã
        tin nhắc tính từ lúc báo, nên khởi động lại không nhắc trùng."""
        kind = key.partition(":")[0]
        rule, env, every = RULES[kind], s.place or self._env, RULES[kind].repeat
        t.about = s.about or t.about
        if t.level is None:
            t.level = s.level
        t.worse = t.worse + 1 if s.level > t.level else 0
        age, of = max(now - t.open.at, timedelta(0)), t.open.notice_id
        if t.worse >= WORSE:
            t.level, t.worse = s.level, 0
            if every is not None:
                t.slot = max(t.slot, (age + every / 2) // every)  # khỏi nhắc ngay sau tin này
            return [Notice(notice_id(key, "worse", f"{of}|{now.isoformat()}"), repeat_kind(key),
                           now, texts.worse(kind, env, now, s.lines, t.about, urgent=rule.urgent),
                           rule.urgent)]
        if every is None or not s.repeat or age // every <= t.slot:
            return []
        t.slot, t.level = age // every, s.level
        # Không phải tin nặng: ban đêm không chuông (DEC-56). Có hạn: Telegram hỏng lâu không dồn.
        return [Notice(notice_id(key, "repeat", f"{of}|{t.slot}"), repeat_kind(key), now,
                       texts.still(kind, env, now, s.lines, t.about, since=t.since or t.open.at,
                                   every=every), expires_at=now + every)]

    def _gap(self, now: datetime) -> list[Notice]:
        """Máy ngủ hoặc treo giữa hai nhịp. Nhiều quãng liền nhau → một tin, khi đã chạy ổn."""
        if self._last is not None and now - self._last >= GAP:
            self._gaps.append((self._last, now))
            self._calm, self._warm = 0, WARM
            for t in self._tracks.values():
                t.bad = t.good = t.worse = 0
            return []
        if not self._gaps:
            return []
        self._calm += 1
        recent = self._slept_at is not None and now - self._slept_at < SLEPT_AGAIN
        if self._calm < (CALM_AGAIN if recent else CALM):
            return []
        gaps, self._gaps, self._slept_at = self._gaps, [], now
        lost = sum(((b - a) for a, b in gaps), timedelta(0))
        lines = [f"Bot đứng từ {texts.clock(gaps[0][0], now)} tới {texts.clock(gaps[-1][1], now)}, "
                 + (f"{len(gaps)} quãng, tổng {texts.span(lost)}." if len(gaps) > 1
                    else f"{texts.span(lost)}."),
                 texts.NO_WATCH, "Giờ đã chạy lại."]
        return [Notice(notice_id("SLEPT", "", gaps[0][0].isoformat()), "SLEPT", now, texts.message(
            texts.WARN, "MÁY VỪA NGỦ HOẶC BỊ TREO", self._env, now, lines))]

    # --- sự việc trong DB -------------------------------------------------------------------------

    def _load(self, now: datetime) -> list[Notice]:
        """Nhịp đầu: lấy lại sự cố đang mở và mốc đã báo. Lần đầu bật Telegram → chỉ báo từ lúc
        này, không gửi lịch sử cũ."""
        hello = self._store.last_at(HELLO)
        base = hello or self._started
        mem = _Memory(self._told(self._facts.safety_mark(base), self._facts.safety_after,
                                 _safety_id),
                      self._told(self._facts.rules_mark(base), self._facts.rules_after, _rules_id),
                      self._facts.starts(self._started - RESTART_WINDOW, self._started))
        new: list[Notice] = []
        if hello is None:
            last = self._facts.safety_after(mem.safety - 1)[:1] if mem.safety else []
            new.append(Notice(notice_id(HELLO, "", ""), HELLO, now, texts.message(
                texts.HELLO, "ĐÃ BẬT CẢNH BÁO", self._env, now, [
                    texts.safety_now(last[0] if last else None, now),
                    "Từ giờ có sự cố là bot báo vào đây.",
                    "Bot chỉ gửi, không đọc tin nhắn của bạn."])))
        elif (trace := self._facts.last_trace(self._started)) is not None \
                and self._started - trace >= DOWN:
            new.append(Notice(notice_id("DOWN", "", trace.isoformat()), "DOWN", now, texts.message(
                texts.GOOD, "APP VỪA BẬT LẠI", self._env, now, [
                    f"App không chạy từ khoảng {texts.clock(trace, now)} tới "
                    f"{texts.clock(self._started, now)} ({texts.span(self._started - trace)}).",
                    texts.NO_WATCH])))
        held = self._src.held
        for n in self._store.still_open(tuple(RULES)):
            if is_held(n.kind) and (held is None or not held.mine(n.kind)):
                new.append(self._let_go(n, now))
                continue
            if self._tracks.setdefault(n.kind, _Track()).open is None:
                self._tracks[n.kind] = _Track(times=1, open=n, about=_about(n))
        self._mem = mem
        return new

    def _let_go(self, n: Notice, now: datetime) -> Notice:
        """Tin mở của một tài khoản bot không còn xem (đổi khóa, bỏ khóa)."""
        end = Notice(notice_id(n.kind, "closed", n.notice_id), n.kind, now, texts.message(
            texts.WARN, "BOT KHÔNG CÒN CANH LỆNH NÀY", self._env, now, [
                f"Đã báo lúc {texts.clock(n.at, now)}: "
                f"{texts.TITLES[n.kind.partition(':')[0]][0]}.",
                "Bot không còn đọc tài khoản đó nên không biết lệnh giờ ra sao.",
                texts.LOOK_YOURSELF], _about(n)), closes=n.notice_id)
        return self._once_per_group(end, "let-go|" + n.kind.partition(":")[2])

    def _told(self, mark: int, read: Callable[[int], Sequence[Any]],
              name: Callable[[Any], str | None]) -> int:
        """Bỏ qua các dòng đầu đã báo rồi hoặc không cần báo (``name`` = ``None``). Dừng ở dòng đầu
        tiên chưa báo: tin đang giữ trong bộ nhớ lúc backend chết thì được báo lại."""
        named = [(r.seq, name(r)) for r in read(mark)]
        known = self._store.known([n for _, n in named if n is not None])
        for seq, n in named:
            if n is not None and n not in known:
                break
            mark = seq
        return mark

    def _safety(self, now: datetime) -> list[Notice]:
        out = []
        rows = self._facts.safety_after(self._mem.safety)
        for r in rows:
            c = r.change
            out.append(Notice(_safety_id(r), "SAFETY", c.at,
                              texts.safety(r, self._env),
                              urgent=SafetyState.HALTED in (c.from_state, c.to_state)))
        if rows:
            self._mem.safety = rows[-1].seq
        return out

    def _rules(self, now: datetime) -> list[Notice]:
        out = []
        rows = self._facts.rules_after(self._mem.rules)
        for r in rows:
            name = _rules_id(r)
            if name is None:
                continue
            out.append(Notice(
                name, "RULES", r.at,
                texts.message(texts.WARN, "SÀN ĐỔI QUY ĐỊNH", self._env, r.at, [
                    f"Binance ({texts.PLACE[r.env]}) vừa đổi: {texts.rules_change(r.old, r.new)}.",
                    "Bot đã cập nhật theo quy định mới."], texts.coin(r.symbol))))
        if rows:
            self._mem.rules = rows[-1].seq
        return out

    # --- nhìn từng nguồn --------------------------------------------------------------------------

    def _see_gate(self, now: datetime) -> dict[str, Seen]:
        blocks = self._src.gate.blocks()
        have = {b.reason for b in blocks}
        if R.GATE_ERROR in have:  # không xét được gì: giữ nguyên mọi sự cố khác
            self._gate_error = True
            return {}
        out: dict[str, Seen] = {}
        if R.MAINTENANCE in have:
            out["MAINTENANCE"] = Seen(True, ("Sàn tạm ngừng để bảo trì.", texts.NO_NEW))
        else:
            out["MAINTENANCE"] = UNKNOWN if R.MAINTENANCE_UNKNOWN in have else FINE
        dates = [texts.EVENT.get(b.event, b.event) for b in blocks
                 if b.reason is R.CALENDAR_UNKNOWN and b.event is not None]
        lines = [f"Không biết giờ ra tin: {', '.join(dates)}."] if dates else []
        if R.FED_NEWS_UNKNOWN in have:
            lines.append("Hơn 1 giờ chưa đọc được tin Fed.")
        out["NEWS_UNREAD"] = Seen(True, (*lines, texts.NO_NEW)) if lines else FINE
        gone, unsure = self._pairs(now)
        for s in self._src.symbols:
            out[f"PAIR_GONE:{s}"] = Seen(
                True, (*gone[s], f"⛔ Bot tạm không mở lệnh mới với {texts.coin(s)}."),
                texts.coin(s)) if s in gone \
                else UNKNOWN if s in unsure else FINE
        lost = [b for b in blocks if b.reason in DATA_REASONS
                and not (b.reason is R.PAIR_UNUSABLE and b.symbol in gone)]
        if self._warm or R.MAINTENANCE in have or any(g.banned for g in self._src.guards):
            out["DATA_LOST"] = UNKNOWN  # chưa nạp xong, hoặc đã có tin khác nói nguyên nhân
        elif not lost:
            out["DATA_LOST"] = FINE
        else:
            text = []
            for why in DATA_REASONS:
                hit = [b.symbol for b in lost if b.reason is why]
                if hit:
                    text.append(texts.DATA_REASON[why.value]
                                + (f": {texts.coins(s for s in hit if s)}." if any(hit) else "."))
            every = any(b.symbol is None for b in lost)
            who = [s for s in self._src.symbols if every or any(b.symbol == s for b in lost)]
            out["DATA_LOST"] = Seen(
                True, (*text, "⛔ Bot tạm không mở lệnh mới với các cặp này."), texts.coins(who))
        return out

    def _pairs(self, now: datetime) -> tuple[dict[str, list[str]], set[str]]:
        """(cặp bị gỡ hoặc ngừng giao dịch → vì sao, cặp chưa biết)."""
        gone: dict[str, list[str]] = {}
        unsure: set[str] = set()
        for s in self._src.symbols:
            views = self._src.rules.views(s) if self._src.rules is not None else []
            why = []
            for v in views:
                place = f"Trên {texts.PLACE[v.env]}:"
                if v.rules is not None and v.rules.delist_at is not None:
                    why.append(f"{place} sẽ bị gỡ lúc {texts.clock(v.rules.delist_at, now)}.")
                if v.error == "SYMBOL_NOT_LISTED":
                    why.append(f"{place} không còn trong danh sách của sàn.")
                elif v.error is not None and v.rules is not None and v.error == v.rules.problem:
                    why.append(f"{place} sàn đang không cho giao dịch.")
            if why:
                gone[s] = why
            elif not views or any(v.status is not SourceStatus.HEALTHY for v in views):
                unsure.add(s)
        return gone, unsure

    def _see_guards(self, now: datetime) -> dict[str, Seen]:
        g = self._src.guards
        if not g:
            return {}
        banned = Seen(True, ("Binance tạm không cho bot truy cập.", texts.NO_NEW,
                             "👉 Đừng khởi động lại app liên tục, có thể bị cấm lâu hơn.")) \
            if any(x.banned for x in g) else \
            Seen(False, ("👉 Bot không tự mở lại. Muốn chạy tiếp thì vào Dashboard.",)) \
            if all(x.answered for x in g) else UNKNOWN
        limited = Seen(True, ("Bot đang giãn bớt số lần hỏi giá. Giá có thể về trễ.",)) \
            if any(x.limited for x in g) else FINE
        return {"IP_BANNED": banned, "RATE_LIMITED": limited}

    def _see_key(self, now: datetime) -> dict[str, Seen]:
        if self._src.key is None:
            return {}
        k = self._src.key.snapshot
        if k.status in ("NOT_RUN", "RUNNING"):
            return {}
        why = tuple(dict.fromkeys(texts.KEY_REASON.get(r, "Quyền của khóa chưa đúng.")
                                  for r in k.reasons if r != "IP_BANNED"))
        if k.status == "FAILED":
            unsafe = Seen(True, (*why, texts.NO_NEW, "👉 Sửa quyền của khóa trên Binance rồi "
                                       "khởi động lại app.")) if why else UNKNOWN
            return {"KEY_UNSAFE": unsafe, "KEY_UNKNOWN": FINE}
        if k.status == "UNKNOWN":
            return {"KEY_UNSAFE": UNKNOWN, "KEY_UNKNOWN": Seen(
                True, ("Chưa hỏi được Binance về quyền của khóa.", "Bot vẫn đang thử lại."))}
        return {"KEY_UNSAFE": FINE, "KEY_UNKNOWN": FINE}

    def _see_clock(self, now: datetime) -> dict[str, Seen]:
        if self._src.clock is None:
            return {}
        c = self._src.clock.snapshot
        def off(seconds: float, to: str) -> str:
            return f"Đồng hồ máy lệch {texts.number(round(abs(seconds), 2))} giây so với {to}."
        line = None
        if c.host_state == "WARN":
            line = off(c.host_offset_s, "giờ chuẩn")
        elif c.binance_state == "SKEW_TOO_HIGH":
            line = off(c.binance_offset_ms / 1000, "Binance")
        elif c.binance_state in ("BAD_SERVER_TIME", "LOCAL_CLOCK_WENT_BACKWARDS"):
            line = "Giờ của máy và của Binance không khớp nhau."
        bad = True if line else False if c.binance_state == "OK" else None
        lines = (line, "👉 Bật tự động chỉnh giờ trên máy.") if line else ()
        return {"CLOCK_SKEW": Seen(bad, lines, stamp=c.host_measured_at)}

    def _see_backup(self, now: datetime) -> dict[str, Seen]:
        if self._src.backup is None:
            return {}
        b = self._src.backup()
        if b.state == "DISABLED":
            return {}
        if b.state == "MISSING":
            return {"BACKUP_BAD": UNKNOWN, "BACKUP_MISSING": Seen(
                True, ("Không thấy thông tin sao lưu nào.",
                       "👉 Xem phần sao lưu của app có đang chạy không."))}
        at = texts.clock(b.finished_at, now) if b.finished_at else "không rõ"
        bad = {"FAILED": f"Lần sao lưu lúc {at} bị lỗi.",
               "STALE": f"Bản sao lưu gần nhất từ {at}, đã quá hạn."}.get(b.state)
        return {"BACKUP_MISSING": FINE, "BACKUP_BAD": Seen(
            True, (bad, "Dữ liệu trong app vẫn còn, nhưng chưa có bản dự phòng mới.")) if bad
            else Seen(False, (f"Bản mới nhất lúc {at}.",))}

    def _see_disk(self, now: datetime) -> dict[str, Seen]:
        out = {}
        for d in self._src.disks():
            if d.used_pct is None:
                continue
            line = (f"{texts.DISK.get(d.name, d.name)}: đã dùng {texts.number(d.used_pct)} %, còn "
                    f"{texts.number(d.free_gb)} GB.")
            for kind, limit, over in (
                    ("DISK_FULL", DISK_FULL_PCT, d.used_pct >= DISK_FULL_PCT),
                    ("DISK_WARN", DISK_WARN_PCT, d.used_pct > DISK_WARN_PCT)):
                bad = True if over else False if d.used_pct <= limit - DISK_SLACK else None
                lines = (line, "👉 Dọn bớt ổ đĩa. Đầy hẳn thì bot không ghi được gì nữa.") \
                    if over else (line,)
                out[f"{kind}:{d.name}"] = Seen(bad, lines)
            if d.used_pct >= DISK_FULL_PCT:
                out[f"DISK_WARN:{d.name}"] = UNKNOWN  # đã có tin nặng hơn
        return out

    def _see_jobs(self, now: datetime) -> dict[str, Seen]:
        s, out = self._src, {}
        if s.scanner is not None:
            at = s.scanner.scanned_at
            late = at is None or now - at > _MIN
            broken = s.scanner.error or (s.jobs.error if s.jobs is not None else None)
            out["LOOP_STOPPED"] = Seen(True, (
                "Bot không có phân tích mới.", "👉 Lâu không hết thì khởi động lại app.")) \
                if late or broken else FINE
        if s.jobs is None or s.job_log is None:
            return out
        stuck = s.jobs.stuck()
        ended: dict[tuple[str, str | None], Any] = {}
        for j in s.job_log.recent(since=now - JOB_WINDOW, limit=1000):  # mới → cũ
            if j.state in (JobState.SUCCEEDED, JobState.DEAD):
                ended.setdefault((j.job_type, j.subject), j)
        for kind in (h.job_type for h in s.jobs.handlers):
            mine = [(subject, j) for (t, subject), j in ended.items() if t == kind]
            name = texts.JOB.get(kind, "Một phần phân tích")
            dead = [subject or "" for subject, j in mine if j.state is JobState.DEAD]
            of = [c for c in s.symbols if any(d.startswith(c) for d in dead)]
            lines = [name + (f" ({texts.coins(of)})" if of else "")
                     + ": bị lỗi, thử lại vẫn không được."] if dead else []
            if kind in stuck:
                lines.append(f"{name}: đang bị treo.")
            out[f"JOB_BAD:{kind}"] = Seen(True, (*lines, "Phần này chưa có kết quả mới.")) \
                if lines else FINE if mine else UNKNOWN
        return out

    def _see_starts(self, now: datetime) -> dict[str, Seen]:
        if self._mem is None:
            return {}
        n = sum(timedelta(0) <= now - t < RESTART_WINDOW
                for t in (*self._mem.starts, self._started))
        return {"RESTART_LOOP": Seen(True, (f"{n} lần trong 30 phút vừa rồi.",
                                            "Bot có thể không theo dõi thị trường liên tục."))
                if n >= RESTARTS else FINE}

    def _see_held(self, now: datetime) -> dict[str, Seen]:
        if self._src.held is None:
            return {}
        return self._src.held.look(now, list(self._tracks), warm=bool(self._warm))

    def _see_bot(self, now: datetime) -> dict[str, Seen]:
        return self._src.bot.blind(now) if self._src.bot is not None else {}

    def _see_db(self) -> Seen:
        if self._db_down:
            return Seen(True, ("Bot không đọc được dữ liệu đã lưu.", texts.NO_NEW))
        if self._gate_error:
            return Seen(True, ("Bot không kiểm tra được điều kiện vào lệnh.", texts.NO_NEW))
        if self._src.recorder is not None and self._src.recorder.unsaved:
            return Seen(True, ("Bot không lưu được dữ liệu mới.",
                               "Nút Dừng khẩn trên Dashboard có thể không có tác dụng.",
                               "👉 Xem ổ đĩa còn chỗ không."))
        return FINE

    # --- luồng nền --------------------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception as e:  # noqa: BLE001 — luồng nền không được chết
                log.error("vòng cảnh báo lỗi", extra={"error_type": type(e).__name__})
            self._stop.wait(TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-alerts", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)


def _safety_id(r: SafetyRow) -> str:
    return notice_id("SAFETY", "", r.change.transition_id)


def _rules_id(r: RulesRow) -> str | None:
    """``None``: bản đầu tiên của một cặp, không phải là đổi."""
    return notice_id("RULES", f"{r.env.value}|{r.symbol}", str(r.seq)) if r.old else None


def _about(n: Notice) -> str:
    """Tin đã gửi nói về gì (vd. ``BTC, ETH``): nằm sau tiêu đề; tin kiểu cũ thì sau giờ ở dòng
    hai."""
    first, second, *_ = [*n.body.split("\n", 2), ""]
    return (second or first).partition(" · ")[2]
