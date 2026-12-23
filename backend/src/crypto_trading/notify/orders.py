"""Thông báo đề xuất lệnh (NTF-05, DEC-47). **Đang tắt**: ``PASSED`` rỗng.

Ba khóa, thiếu một là không gửi: tên chiến lược nằm trong ``PASSED``; đề xuất còn hạn; chưa từng gửi
mã đề xuất đó. Đây là **đề xuất**, chưa qua bước duyệt (RSK-04 chưa có) và chưa lên sàn; tin luôn
nói rõ điều đó. Thiếu số nào thì ghi thiếu, không đoán.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal

from sqlalchemy.exc import SQLAlchemyError

from crypto_trading.common.enums import SafetyState, Side, SourceStatus
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.contracts.strategy import StrategyResult, TradeProposal
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.ingestion.live import Quote
from crypto_trading.notify import texts
from crypto_trading.notify.notice import Notice, notice_id
from crypto_trading.risk import policy
from crypto_trading.risk.sizing import Refused, size_order, stop_on_tick
from crypto_trading.safety.entry_gate import EntryBlock, EntryGate
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.notices import Once
from crypto_trading.strategy.breakout import JOB

log = logging.getLogger("crypto_trading.alerts")

ORDER = "ORDER"
#: Chiến lược **đã qua bài kiểm**. Thêm tên ở đây là bật thông báo vào lệnh cho nó: phải có kết quả
#: kiểm trong ``docs/thiet-ke/`` và một quyết định (DEC) người dùng duyệt.
PASSED: frozenset[str] = frozenset()
#: Đã kiểm và **không đạt**: không bao giờ gửi, kể cả khi ai đó thêm nhầm vào danh sách trên.
FAILED = frozenset({"breakout-1"})


def enabled(passed: frozenset[str] = PASSED) -> frozenset[str]:
    return passed - FAILED


def recent_proposals(jobs: JobLogStore, strategy: str, now: datetime) -> list[TradeProposal]:
    """Đề xuất trong một ngày qua; tính lại cùng một nến thì giữ bản đầu tiên."""
    out: dict[str, TradeProposal] = {}
    for row in jobs.results_between({JOB: strategy}, since=now - timedelta(days=1), until=now):
        if p := StrategyResult.model_validate(row.result).proposal:
            out.setdefault(p.proposal_id, p)
    return list(out.values())


@dataclass(frozen=True)
class OrderSources:
    gate: EntryGate
    safety: Callable[[], SafetyState]
    #: (tên chiến lược, lúc này) → các đề xuất gần đây của nó.
    proposals: Callable[[str, datetime], Sequence[TradeProposal]]
    quote: Callable[[str], tuple[Quote | None, SourceStatus]]
    profile: Callable[[], RiskProfile | None]
    #: Bộ lọc của sàn **nhận lệnh**.
    rules: Callable[[str], SymbolRules | None]


class Orders:
    def __init__(self, src: OrderSources, once: Once, env: str, *,
                 passed: frozenset[str] = PASSED) -> None:
        self._src, self._once, self._env = src, once, env
        self._names = enabled(passed)

    def due(self, now: datetime) -> list[Notice]:
        """DB hỏng → ném lỗi, nhịp sau thử lại; quá hạn thì bỏ."""
        found = {notice_id(ORDER, "", p.proposal_id): p for name in sorted(self._names)
                 for p in self._src.proposals(name, now)
                 if p.strategy == name and p.created_at <= now < p.expires_at}
        new = self._once.new(list(found))
        out = [Notice(i, ORDER, now, self._text(p, now), expires_at=p.expires_at)
               for i, p in found.items() if i in new]
        self._once.done(new)
        return out

    def _text(self, p: TradeProposal, now: datetime) -> str:
        side = p.side
        quote, status = self._src.quote(p.symbol)
        price = None if quote is None or status is not SourceStatus.HEALTHY else \
            quote.ask if side is Side.LONG else quote.bid
        rules = self._src.rules(p.symbol)
        stop = stop_on_tick(side, p.stop, rules.tick_size) if rules is not None else p.stop
        lines = [
            f"📌 {p.symbol} · {'MUA' if side is Side.LONG else 'BÁN'} · chiến lược {p.strategy}",
            f"💵 Giá lúc {texts.clock(now, now)}: "
            + (texts.number(price) if price is not None else "THIẾU, giá đang đứng"),
            f"🛑 SL: {texts.number(stop)}",
            *self._size(p, price, stop, rules),
            f"⌛ Hết hạn: {texts.clock(p.expires_at, now)}"]
        if why := self._stopped(p, price, now):
            lines.append(f"⛔ LÚC NÀY KHÔNG VÀO ĐƯỢC: {'; '.join(why)}.")
        lines += ["", "Chưa qua bước duyệt lệnh.",
                  "Đây là kết quả tính của bot, không phải lời khuyên mua bán."]
        return texts.message(texts.ORDER, "ĐỀ XUẤT LỆNH, CHƯA GỬI LÊN SÀN", self._env, now, lines)

    def _size(self, p: TradeProposal, price: Decimal | None, stop: Decimal,
              rules: SymbolRules | None) -> list[str]:
        profile = self._src.profile()
        miss = [m for m, bad in (("chưa đặt hồ sơ rủi ro", profile is None),
                                 ("không có giá lúc này", price is None),
                                 ("không có quy định của sàn", rules is None),
                                 ("không có bảng ký quỹ của cặp này",
                                  p.symbol not in WEB_TABLES)) if bad]
        if miss:
            return [f"❗ THIẾU: {', '.join(miss)} nên chưa tính được khối lượng, đòn bẩy, giá "
                    "thanh lý, mức lỗ."]
        try:
            got = size_order(side=p.side, entry=price, stop=stop, risk_budget=profile.risk_budget,
                             available=profile.paper_capital, max_leverage=profile.max_leverage,
                             costs=policy.COSTS, rules=rules, table=WEB_TABLES[p.symbol])
        except SQLAlchemyError:
            raise
        except Exception as e:  # noqa: BLE001 — vẫn báo đề xuất, nói rõ là không có số
            log.error("không tính được khối lượng", extra={"error_type": type(e).__name__})
            return ["❗ THIẾU: không tính được khối lượng."]
        money = f"vốn giả lập {texts.number(profile.paper_capital)} USDT, rủi ro " \
                f"{texts.number(profile.risk_percent)} %"
        if isinstance(got, Refused):
            need = f", cần ít nhất {texts.number(_up(got.need))} USDT" if got.need else ""
            return [f"⛔ KHÔNG ĐẶT ĐƯỢC với {money}: {texts.REFUSAL.get(got.reason, got.reason)}"
                    f"{need}."]
        liq = "không có" if got.liquidation is None else \
            texts.number(stop_on_tick(p.side, got.liquidation, rules.tick_size))
        value = got.notional.quantize(Decimal(1), ROUND_HALF_EVEN)
        return [f"📦 Khối lượng: {texts.number(got.qty)} {texts.coin(p.symbol)} "
                f"({texts.number(value)} USDT)",
                f"⚖️ Đòn bẩy: x{got.leverage}", f"💥 Giá thanh lý: {liq}",
                f"📉 Lỗ nếu chạm SL: {texts.number(_up(got.loss_at_stop))} USDT, gồm phí và trượt "
                "giá",
                f"🧮 Tính theo {money}"]

    def _stopped(self, p: TradeProposal, price: Decimal | None, now: datetime) -> list[str]:
        out = []
        state = self._src.safety()
        if state is not SafetyState.ACTIVE:
            out.append(f"bot đang {texts.STATE[state]}")
        mine: list[EntryBlock] = [b for b in self._src.gate.blocks()
                                  if b.symbol in (None, p.symbol)]
        if mine:
            why = dict.fromkeys(texts.BLOCK_RULE.get(b.reason.value, "thiếu dữ liệu") for b in mine)
            out.append(f"đang tạm chặn ({', '.join(why)})")
        if price is not None and (problem := p.entry_problem(price, now)) is not None:
            out.append(texts.ENTRY_PROBLEM.get(problem, problem))
        return out


def _up(v: Decimal) -> Decimal:
    """Số tiền lỗ, số tiền cần: làm tròn lên để không nói nhẹ đi."""
    return v.quantize(Decimal("0.01"), ROUND_CEILING)
